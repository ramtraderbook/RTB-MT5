"""Read-only reuse preview for the reusable strategy library (feature
`reusable-strategy-library`, work unit T3).

WHAT THIS MODULE IS. The one place an ALREADY PUBLISHED library version is
described and measured against a PROPOSED evaluation -- and it is read-only in
the strict sense: nothing here writes a row, publishes a blob, creates a
campaign or a research request, dispatches a job, opens a terminal or spends an
out-of-sample look. Every method is a SELECT or a read of bytes that already
exist, and `preview_reuse()` answers a question rather than taking an action.

WHY A SEPARATE MODULE FROM `service`. Publication RESOLVES an authorship from
native authority and commits it. The preview only READS what publication left
behind, which is a different permission profile and a different failure
taxonomy. Keeping them apart is what lets the operator API serve the library --
whose only imports are `rtb.storage.*` and the pure contract types -- without
loading the generation/verification graph.

WHY THE WRITING ENTRY POINT IS NOT HERE ANY MORE (work unit T4b, part 1).
`StrategyLibraryMaterializationService.materialize()` copies a published
version's retained source into a DRAFTED design's own workspace, and it is the
one operation in this package that writes a file. It lives in
`rtb.strategy_library.materialization`, NOT here, and it CALLS
`preview_reuse()` rather than restating its rules -- so the behaviour is the
same as when the two shared a module, while this module's read-only claim is
now an IMPORT LIST instead of a docstring: nothing reachable from here imports
`rtb.flow.authoring`, and `preview_reuse()`, `list_library()` and
`get_version()` still write nothing. A dependency runs one way only -- the
materialization imports the preview, never the reverse -- so a surface that
only reads the library cannot reach the writer at all.

THE THREE-VALUED ANSWER, AND WHY IT IS THREE. Every criterion reports exactly
one of `compatible`, `incompatible` or `unknown`, and the distinction is the
whole point rather than a nuance:

- `incompatible` -- the AUTHORITY says no. The version's manifest digest is not
  the one selected; a pinned kernel dependency's bytes differ from the digest
  the version was built against; the requested input is outside the declared
  contract; the selected profile's account currency is not the currency the
  version's own evaluation was validated under.
- `unknown` -- the authority is SILENT. No expected manifest digest was
  supplied, so the selection is not pinned; no execution profile was selected,
  so nothing can be said about the account; no stored record declares which
  timeframes or directions this version supports.
- `compatible` -- every authority consulted agrees. A dimension the request
  does not declare at all (no timeframe, no direction, no reference capital) is
  NOT checked, and is reported `compatible` with a basis that says so --
  answering `unknown` there would be a verdict about a question nobody asked.

An unproven premise is NEVER reported as agreement. `unknown` and
`executable=False` travel together (`StrategyReusePreview.executable`), and
`qualified=False` blocks execution independently, because the two questions are
different: "is this version's contract compatible with the evaluation you
described" and "has this version's own chain been technically observed". See
`StrategyReusePreview` for the exact rule.

WHAT EACH CRITERION CONSULTS, stated because "we validated it" is not a
statement anyone can check:

- `selection` -- the version's immutable manifest digest vs the digest the
  caller selected;
- `source_integrity` -- the retained authored blob under the
  application-selected artifact root, re-hashed;
- `kernel_dependencies` -- the version's pinned kernel file digests vs those
  files under the application-selected kernel root;
- `supported_inputs` -- the version's published supported-input contract vs the
  requested inputs;
- `timeframe` -- the timeframe of the native evidence context the version's own
  observations were recorded with;
- `direction` -- the version's OWN immutable records: the declaration the
  write-once design carries, the same declaration as the version's published
  evidence context recorded it, and the native example verdicts the persisted
  semantic attestation holds for THAT design. A requested direction is
  `compatible` only when the declaration is established, declares it, and an
  example of the design asserting it was actually VERIFIED by the native run;
  a declaration whose examples have no matching verdict stays `unknown`, and a
direction the declaration excludes is `incompatible` (the declaration is the
  authority that says so). Nothing about this criterion consults the requested
  market: it answers about DIRECTION, and the timeframe/profile criteria answer
  about scope. The verdict is scoped to the version's own observed market and
  timeframe by construction -- the native example was verified there -- and a
  different market needs its own full native verification;
- `profile` -- the stored professional execution profile (`get_selectable`, the
  SAME admission campaign creation uses), consulted for the SCOPE the request
  declares: its symbol, its timeframe and its required evaluation-window set.
  All three must be DECLARED, and that is not pedantry: `get_selectable()` skips
  every scope argument left unset, so an undeclared market or window would
  present an authority that was never consulted as one that agreed -- which is
  how a preview could report `executable: true` for an evaluation nobody
  described;
- `capital` -- the selected profile's deposit, which is this codebase's capital
  authority;
- `risk_currency` -- the account currency of the profile the version's OWN
  campaign was validated under, vs the selected profile's;
- `volume_prerequisites` -- the version's declared lot bounds vs the selected
  profile's symbol volume minimum/maximum/step, AND a requested lot against that
  same grid: a volume that is not on the broker's step is refused rather than
  rounded, because rounding silently changes the position size and a round UP
  can land above the ceiling the version was approved under. When no lot input
  is exposed, an original fixed-cash-risk design instead needs a broker-grid
  volume inside its immutable sizing clamps and the broker limits. Its unused
  zero fixed-lot input is not a requested volume. This checks prerequisites,
  not that a particular future stop can be sized or a realized-loss guarantee.

The plan's rule for the last two is that a USD 50 risk ceiling must never be
silently read as "50 units of whatever this account holds": the numeric ceiling
is stored WITHOUT a currency, just as its meaning comes from the account it was
validated under. When either side cannot be established -- a campaign with no
bound profile, a profile whose payload is not a verified schema-v2 record, a
session that selected no profile at all -- the answer is `unknown`, never a
conversion and never an assumption that the two currencies match.

WHERE THE PROFILE VALUES COME FROM. `rtb.storage.profile_authority` and
`rtb.storage.campaigns.ExecutionProfileRepository.get_selectable()` -- the
storage-safe surface the API already uses for its own compatibility projection,
which is why this module can serve both the operator API and the research MCP
session without either of them importing `rtb.tester`.

NOTHING A CALLER SENDS IS A PATH OR SOURCE. A request carries identifiers,
digests, symbols/timeframes/directions and input VALUES. The artifact root and
the kernel root are constructor state (application-selected), never arguments,
so no request can name a filesystem location and no traversal is expressible.
`_require_identifier()` refuses whitespace, path separators and non-ASCII in
every identifier this module echoes or looks up.

NOT AN APPROVAL. A `compatible` criterion set is a statement about a CONTRACT,
never about profitability, and never a transfer of the approval another market
received. A library version's own market result stays where it was measured.

NOTHING HERE SERVES A FILESYSTEM LOCATION, and that is enforced rather than
promised. A stored `native_result_reference` is projected through
`public_native_result_reference()`: a token-shaped reference passes verbatim and
anything path-shaped is replaced by an explicit redaction marker instead of
being forwarded. A filesystem diagnostic is never forwarded either -- the
source-integrity criterion reports the failure KIND and logs the raw exception,
because `OSError`, and the storage messages that wrap it, carry the path they
failed on.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import math
import re
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_CEILING, Decimal
from pathlib import Path

from rtb.causal_manifest import CAUSAL_TIMEFRAME_SECONDS
from rtb.dependency_timeframes import timeframe_portable
from rtb.evaluation_dataset import parse_evaluation_dataset_manifest
from rtb.flow.models import PositionSizingMode, StrategyDesign
from rtb.storage.campaigns import (
    ExecutionProfileRepository,
    ExecutionProfileSelectionError,
)
from rtb.storage.errors import StorageError
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.storage.strategy_library import (
    LIBRARY_INPUT_KINDS,
    LibraryDependencyManifest,
    LibraryEvaluationLinkRecord,
    LibraryRegistrationPendingRecord,
    LibraryStrategyRecord,
    LibrarySupportedInput,
    LibraryTechnicalEvidenceRecord,
    LibraryVersionRecord,
    StrategyLibrary,
    StrategyLibraryArtifactIntegrityError,
    StrategyLibraryArtifactMissingError,
    StrategyLibraryArtifactStore,
    StrategyLibraryContractError,
    StrategyLibraryPublicationRepository,
    StrategyLibraryRepository,
)
from rtb.strategy_library.authored_account import derive_authored_account
from rtb.strategy_library.authored_account import profile_values as _profile_values
from rtb.strategy_library.authored_account import text_or_none as _text_or_none
from rtb.strategy_library.models import (
    LIBRARY_DIRECTIONS,
    TechnicalQualification,
    declared_direction_authority,
)
from rtb.strategy_library.service import (
    AUTHORING_INPUT_NAMES,
)
from rtb.strategy_library.source_resolution import (
    ResolvedVersionSource,
    SourceResolutionRefusedError,
    _columns,
    local_version_qualification,
    resolve_version_source,
)

__all__ = [
    "LIBRARY_PREVIEW_CRITERIA",
    "LIBRARY_PREVIEW_STATUSES",
    "REDACTED_NATIVE_RESULT_REFERENCE",
    "LibraryEvaluationLinkView",
    "LibraryEvidenceView",
    "LibraryPendingView",
    "LibraryStrategyView",
    "LibraryVersionDetailView",
    "LibraryVersionView",
    "PreviewCriterion",
    "StrategyLibraryPreviewContractError",
    "StrategyLibraryPreviewError",
    "StrategyLibraryPreviewNotFoundError",
    "StrategyLibraryPreviewService",
    "StrategyReusePreview",
    "StrategyReuseRequest",
    "default_kernel_root",
    "default_library_artifact_root",
    "public_native_result_reference",
]

logger = logging.getLogger("rtb.strategy_library.preview")

LIBRARY_PREVIEW_STATUSES: tuple[str, ...] = ("compatible", "incompatible", "unknown")
"""The closed three-valued vocabulary of one criterion, and of the aggregate.

`incompatible` is a refusal the authority supports; `unknown` is the absence of
an authority to ask. Collapsing them would be the exact failure this feature
exists to avoid: reporting an unverified premise as agreement.
"""

LIBRARY_PREVIEW_CRITERIA: tuple[str, ...] = (
    "selection",
    "source_integrity",
    "kernel_dependencies",
    "supported_inputs",
    "timeframe",
    "direction",
    "profile",
    "capital",
    "risk_currency",
    "volume_prerequisites",
)
"""Every criterion, in the canonical order every projection walks.

Canonical order is what makes a payload comparable between two calls and what
makes the FIRST blocker deterministic: a hand-kept list in a report would name a
different blocker than the payload it summarizes (`CLAUDE.md`'s own lesson about
derived enumerations).

UNDECLARED VERSUS UNDECIDABLE, stated once because it governs every criterion:
a criterion checks a CLAIM the request makes. A dimension the request does not
declare is not checked, and is reported `compatible` with a basis that says so --
reporting `unknown` there would be a verdict about a question nobody asked. A
dimension the request DOES declare, for which no stored authority exists to
check it against (a direction no record declares support for), is `unknown`, and
`unknown` is never executable.

ONE EXCEPTION, and it is not a contradiction of that rule but the reason the
rule needs it: `profile` cannot make a scoped CLAIM AT ALL without the scope.
`get_selectable()` takes symbol, period and windows as OPTIONAL filters and
therefore silently skips whichever are unset, so a request that declares no
market and no evaluation window would get `compatible` from an authority that
never compared anything. An evaluation is run on a named market over a named
window set; when either is missing, this criterion is `unknown` and `executable`
is `false`, which is what keeps a preview from authorizing something nobody
described.
"""

_SHA256_HEX = re.compile(r"[0-9a-f]{64}\Z")
_TIMESTAMP_UTC = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\Z")
_KERNEL_DEPENDENCY_PREFIX = "Include/RTB/"
_DIRECTIONS: tuple[str, ...] = LIBRARY_DIRECTIONS
"""The closed direction vocabulary every request is validated against.

An ALIAS of `rtb.strategy_library.models.LIBRARY_DIRECTIONS` rather than a
second copy: the request vocabulary, the labels a design declares and the labels
persisted into a version's evidence context are ONE closed set, and a local
`("LONG", "SHORT")` here is exactly the hand-kept duplicate that drifts.
"""

REDACTED_NATIVE_RESULT_REFERENCE = "redacted-native-result-reference"
"""What a path-shaped stored reference is projected as, instead of itself.

An evaluation link's `native_result_reference` is free text the storage writer
accepts as-is, so it can hold whatever a native writer decided to put there --
including a filesystem location. This projection serves both the operator API
and the research MCP session, and neither may hand a caller a location for an
unapproved artifact. A reference that is a TOKEN is therefore forwarded verbatim
(an identifier, a stage name, a digest), and one that is not -- anything carrying
a path separator, a drive prefix, whitespace, non-ASCII text or an unbounded
length -- is replaced by this marker. The marker is deliberate rather than
`None`: it says "a reference is recorded and withheld", which is a different
truth from "no reference was recorded".
"""

_NATIVE_REFERENCE_MAX_LENGTH = 200
_NATIVE_REFERENCE_DRIVE_PREFIX = re.compile(r"[A-Za-z]:")
_NATIVE_REFERENCE_SEPARATOR = re.compile(r"[/\\]")
_LOT_INPUT_NAMES: tuple[str, ...] = ("InpFixedLot",)
"""The one kernel input whose bounds describe a VOLUME.

`InpRiskPerTrade` is deliberately NOT here even though it also bounds the
position: it declares an amount of ACCOUNT CURRENCY, and comparing an amount of
money against a symbol's volume ceiling would be a category error that happened
to look plausible -- a declared minimum risk of `0.0` is a legitimate "no
positive risk floor", while a minimum VOLUME of `0.0` is a lot the broker
cannot fill. Its bounds are checked where they belong, by the supported-input
criterion and the `risk_currency` criterion.

WHAT THIS CRITERION DOES NOT CHECK, stated because the omission is deliberate:
the volume a `fixed_cash_risk` design will DERIVE from that amount depends on
the stop distance and the profile's tick-value conversion, and neither is
available to a read-only preview. The profile's symbol contract and the exact
decisive-evaluation dataset it was captured against are reported as evidence,
and the conversion itself belongs to the evaluation, not to this projection.
"""


# --- Typed errors --------------------------------------------------------


class StrategyLibraryPreviewError(StorageError):
    """Base class for every typed failure raised by this module."""


class StrategyLibraryPreviewContractError(StrategyLibraryPreviewError):
    """A caller-supplied request value is malformed.

    Raised BEFORE any lookup, so a malformed request never becomes a lookup
    miss and never reaches a filesystem operation. An HTTP surface maps it to
    422 and an MCP surface to its error envelope.
    """


class StrategyLibraryPreviewRefusedError(StrategyLibraryPreviewError):
    """The version's durable source cannot be verified, so it is never admitted (T4b2a).

    A pending intent, a missing or tampered durable proof, a foreign signature or
    a local catalog row that disagrees with the durable identity. The message
    names no path.
    """


class StrategyLibraryPreviewNotFoundError(StrategyLibraryPreviewError):
    """The library strategy or version a request names does not exist."""


# --- Identifier and value validation -------------------------------------


def _require_identifier(value: object, *, field_name: str) -> str:
    """A library identity: non-empty, ASCII, with no whitespace or separator.

    Deliberately stricter than "whatever the database will accept", because the
    value is echoed into a projection and used to address rows: a path
    separator, a whitespace run or non-ASCII text has no legitimate meaning in
    an identifier, and refusing it here is what makes "no request can name a
    location" structural rather than a promise.
    """
    if not isinstance(value, str) or not value.strip():
        raise StrategyLibraryPreviewContractError(f"{field_name} must be a non-empty string")
    if not value.isascii():
        raise StrategyLibraryPreviewContractError(f"{field_name} must be ASCII")
    if "/" in value or "\\" in value or any(character.isspace() for character in value):
        raise StrategyLibraryPreviewContractError(
            f"{field_name} must not contain whitespace or a path separator"
        )
    return value


def _require_digest(value: object, *, field_name: str) -> str:
    if not isinstance(value, str) or _SHA256_HEX.fullmatch(value) is None:
        raise StrategyLibraryPreviewContractError(
            f"{field_name} must be a lowercase hexadecimal SHA-256 digest (64 characters)"
        )
    return value


def _require_timestamp(value: object, *, field_name: str) -> str:
    if not isinstance(value, str) or _TIMESTAMP_UTC.fullmatch(value) is None:
        raise StrategyLibraryPreviewContractError(
            f"{field_name} must be a UTC timestamp like 2026-09-23T00:00:00Z"
        )
    return value


def _require_text(value: object, *, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StrategyLibraryPreviewContractError(f"{field_name} must be a non-empty string")
    return value


def _require_finite(value: object, *, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise StrategyLibraryPreviewContractError(f"{field_name} must be a number")
    if not math.isfinite(float(value)):
        raise StrategyLibraryPreviewContractError(f"{field_name} must be finite")
    return float(value)


def default_library_artifact_root(generation_root: str | Path) -> Path:
    """`<generation_root>.parent / "strategy-library"`.

    The SAME sibling rule `rtb.mcp.session.DEFAULT_STRATEGY_LIBRARY_ROOT`
    applies to the generation root (`DEFAULT_WORKSPACE_ROOT.parent /
    "strategy-library"`), expressed once here so the operator API can name the
    default managed root WITHOUT importing `rtb.mcp` (forbidden for this
    package) and without inventing a second layout. A composition root that
    selects another application-owned root for the research session is
    unaffected: this is the DEFAULT, and a surface that knows its own root
    passes it explicitly.
    """
    return Path(generation_root).parent / "strategy-library"


def default_kernel_root() -> Path:
    """`<repository>/backend/mql5/kernel`, the audited kernel source root.

    Derived from this file's own location rather than from
    `rtb.flow.generation.DEFAULT_KERNEL_ROOT`, because importing that module
    loads the generation/tester graph this package must not require of the
    operator API. The two are pinned equal by a test, so a layout change fails
    the build instead of silently pointing the dependency check at nothing.
    """
    return Path(__file__).resolve().parents[3] / "mql5" / "kernel"


# --- Typed read-only projections -----------------------------------------


@dataclass(frozen=True, slots=True)
class PreviewCriterion:
    """One answered question of the preview, with its basis.

    `evidence` is DISCLOSURE: the digests, identifiers and observed values the
    answer rests on, so a reader can check the reasoning instead of trusting
    the verdict. It never carries a filesystem path.
    """

    name: str
    status: str
    reason: str
    evidence: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.name not in LIBRARY_PREVIEW_CRITERIA:
            raise StrategyLibraryPreviewContractError(
                f"criterion name {self.name!r} is not one of "
                + ", ".join(LIBRARY_PREVIEW_CRITERIA)
            )
        if self.status not in LIBRARY_PREVIEW_STATUSES:
            raise StrategyLibraryPreviewContractError(
                f"criterion {self.name!r} declares status {self.status!r}, which is not one of "
                + ", ".join(LIBRARY_PREVIEW_STATUSES)
            )
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise StrategyLibraryPreviewContractError(
                f"criterion {self.name!r} must state a reason"
            )

    def to_document(self) -> dict[str, object]:
        return {
            "evidence": dict(self.evidence),
            "name": self.name,
            "reason": self.reason,
            "status": self.status,
        }


@dataclass(frozen=True, slots=True)
class StrategyReuseRequest:
    """What a caller asks the preview to measure -- never a path or bytes.

    `version_id` is optional ONLY so a caller can ask "what is known about an
    evaluation I have not selected a version for yet"; the honest answer is
    then a preview whose every criterion is `unknown`. Every other field is an
    OPTIONAL declaration of the proposed evaluation: an omitted one produces
    `unknown` for the criteria that cannot be answered without it, which is the
    point rather than a gap.

    `evaluation_windows` is a SET rather than one pair because that is exactly
    the input the admission authority consumes: at campaign creation
    `require_professionally_eligible()` is handed every window the campaign's
    own configs require, and it refuses unless the profile's decisive dataset
    covers that whole set. One pair could describe no such evaluation, so
    declaring a subset is `incompatible` and declaring nothing is `unknown` --
    neither is reported as agreement, and neither can be executable.
    """

    version_id: str | None = None
    library_strategy_id: str | None = None
    expected_manifest_sha256: str | None = None
    symbol: str | None = None
    timeframe: str | None = None
    direction: str | None = None
    profile_id: int | None = None
    requested_capital: float | None = None
    requested_inputs: Mapping[str, object] | None = None
    evaluation_windows: Sequence[Sequence[str]] | None = None

    def __post_init__(self) -> None:
        if self.version_id is not None:
            object.__setattr__(
                self,
                "version_id",
                _require_identifier(self.version_id, field_name="version_id"),
            )
        if self.library_strategy_id is not None:
            object.__setattr__(
                self,
                "library_strategy_id",
                _require_identifier(self.library_strategy_id, field_name="library_strategy_id"),
            )
        if self.expected_manifest_sha256 is not None:
            object.__setattr__(
                self,
                "expected_manifest_sha256",
                _require_digest(
                    self.expected_manifest_sha256, field_name="expected_manifest_sha256"
                ),
            )
        for name in ("symbol", "timeframe"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _require_text(value, field_name=name))
        if self.direction is not None:
            direction = _require_text(self.direction, field_name="direction")
            if direction not in _DIRECTIONS:
                raise StrategyLibraryPreviewContractError(
                    f"direction must be one of {', '.join(_DIRECTIONS)}"
                )
            object.__setattr__(self, "direction", direction)
        if self.profile_id is not None:
            if isinstance(self.profile_id, bool) or not isinstance(self.profile_id, int):
                raise StrategyLibraryPreviewContractError(
                    "profile_id must be an integer when supplied"
                )
            if self.profile_id <= 0:
                raise StrategyLibraryPreviewContractError("profile_id must be positive")
        if self.requested_capital is not None:
            object.__setattr__(
                self,
                "requested_capital",
                _require_finite(self.requested_capital, field_name="requested_capital"),
            )
        if self.requested_inputs is not None:
            if not isinstance(self.requested_inputs, Mapping):
                raise StrategyLibraryPreviewContractError(
                    "requested_inputs must be a mapping of input name to value"
                )
            declared: dict[str, object] = {}
            for key, value in self.requested_inputs.items():
                if not isinstance(key, str) or not key.strip():
                    raise StrategyLibraryPreviewContractError(
                        "requested_inputs keys must be non-empty strings"
                    )
                if value is not None and not isinstance(value, (bool, int, float, str)):
                    raise StrategyLibraryPreviewContractError(
                        f"requested_inputs[{key!r}] must be a boolean, number, string or null"
                    )
                if isinstance(value, float) and not math.isfinite(value):
                    raise StrategyLibraryPreviewContractError(
                        f"requested_inputs[{key!r}] must be finite"
                    )
                declared[key] = value
            object.__setattr__(self, "requested_inputs", declared)
        windows = self.evaluation_windows
        if windows is not None:
            if isinstance(windows, (str, bytes)) or not isinstance(windows, Sequence):
                raise StrategyLibraryPreviewContractError(
                    "evaluation_windows must be a sequence of [start_utc, end_utc] pairs"
                )
            declared_windows: list[tuple[str, str]] = []
            for item in windows:
                if isinstance(item, (str, bytes)) or not isinstance(item, Sequence):
                    raise StrategyLibraryPreviewContractError(
                        "evaluation_windows entries must be [start_utc, end_utc] pairs"
                    )
                if len(item) != 2:
                    raise StrategyLibraryPreviewContractError(
                        "evaluation_windows entries must carry exactly a start and an end "
                        "timestamp"
                    )
                start = _require_timestamp(
                    item[0], field_name="evaluation_windows start_utc"
                )
                end = _require_timestamp(item[1], field_name="evaluation_windows end_utc")
                if end <= start:
                    raise StrategyLibraryPreviewContractError(
                        "every evaluation window's end_utc must be later than its start_utc"
                    )
                declared_windows.append((start, end))
            if not declared_windows:
                raise StrategyLibraryPreviewContractError(
                    "evaluation_windows must declare at least one window when it is supplied"
                )
            object.__setattr__(self, "evaluation_windows", tuple(declared_windows))

    def to_document(self) -> dict[str, object]:
        return {
            "direction": self.direction,
            "expected_manifest_sha256": self.expected_manifest_sha256,
            "library_strategy_id": self.library_strategy_id,
            "profile_id": self.profile_id,
            "requested_capital": self.requested_capital,
            "requested_inputs": (
                None if self.requested_inputs is None else dict(self.requested_inputs)
            ),
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "version_id": self.version_id,
            "evaluation_windows": (
                None
                if self.evaluation_windows is None
                else _window_evidence(self.evaluation_windows)
            ),
        }


@dataclass(frozen=True, slots=True)
class LibraryEvidenceView:
    """One observed check of one version, as persisted (never re-derived)."""

    evidence_id: str
    check_kind: str
    state: str
    observed_at_utc: str
    recorded_at_utc: str
    subject_source_sha256: str | None
    subject_ex5_sha256: str | None
    design_id: str
    campaign_id: str
    candidate_id: str
    context: Mapping[str, object]
    detail: Mapping[str, object]

    def to_document(self) -> dict[str, object]:
        return {
            "campaign_id": self.campaign_id,
            "candidate_id": self.candidate_id,
            "check_kind": self.check_kind,
            "context": dict(self.context),
            "design_id": self.design_id,
            "detail": dict(self.detail),
            "evidence_id": self.evidence_id,
            "observed_at_utc": self.observed_at_utc,
            "recorded_at_utc": self.recorded_at_utc,
            "state": self.state,
            "subject_ex5_sha256": self.subject_ex5_sha256,
            "subject_source_sha256": self.subject_source_sha256,
        }

    @classmethod
    def from_record(cls, record: LibraryTechnicalEvidenceRecord) -> LibraryEvidenceView:
        return cls(
            evidence_id=record.evidence_id,
            check_kind=record.check_kind,
            state=record.state,
            observed_at_utc=record.observed_at_utc,
            recorded_at_utc=record.recorded_at_utc,
            subject_source_sha256=record.subject_source_sha256,
            subject_ex5_sha256=record.subject_ex5_sha256,
            design_id=record.design_id,
            campaign_id=record.campaign_id,
            candidate_id=record.candidate_id,
            context=_decoded_object(record.context_json, field_name="evidence context"),
            detail=_decoded_object(record.detail_json, field_name="evidence detail"),
        )


@dataclass(frozen=True, slots=True)
class LibraryVersionView:
    """One immutable version, with its CURRENT technical qualification.

    `qualification` is `None` for a version that records no provenance digest:
    nothing can be attributed to such a version, and reporting an empty check
    set as if it were a projection of observations would be a claim the row
    cannot support.
    """

    version_id: str
    library_strategy_id: str
    description: str
    created_at_utc: str
    source_sha256: str
    manifest_sha256: str
    provenance_sha256: str | None
    dependencies: LibraryDependencyManifest
    supported_inputs: tuple[LibrarySupportedInput, ...]
    qualification: TechnicalQualification | None
    subject_symbol: str | None
    subject_timeframe: str | None

    @property
    def qualified(self) -> bool:
        """`True` only when every native check recorded `passed`."""
        return self.qualification is not None and self.qualification.qualified

    @property
    def eligible_for_compatibility_execution(self) -> bool:
        """Whether the version may be used for an execution evaluation at all."""
        return self.qualified

    def to_document(self) -> dict[str, object]:
        return {
            "checks": (
                None
                if self.qualification is None
                else {
                    check.check_kind: check.state
                    for check in self.qualification.checks
                }
            ),
            "created_at_utc": self.created_at_utc,
            "dependencies": {
                "dependencies": [
                    {"path": item.path, "sha256": item.sha256}
                    for item in self.dependencies.dependencies
                ],
                "kernel_version": self.dependencies.kernel_version,
            },
            "description": self.description,
            "eligible_for_compatibility_execution": (
                self.eligible_for_compatibility_execution
            ),
            "library_strategy_id": self.library_strategy_id,
            "manifest_sha256": self.manifest_sha256,
            "provenance_sha256": self.provenance_sha256,
            "qualified": self.qualified,
            "source_sha256": self.source_sha256,
            "subject_symbol": self.subject_symbol,
            "subject_timeframe": self.subject_timeframe,
            "supported_inputs": [_supported_input_document(item) for item in self.supported_inputs],
            "technical_qualification": (
                None
                if self.qualification is None
                else self.qualification.to_document()
            ),
            "version_id": self.version_id,
        }


@dataclass(frozen=True, slots=True)
class LibraryPendingView:
    """One authorship still waiting for user-confirmed publication metadata.

    `resolved_version_id` is derived, exactly as migration 087 defines
    completion: a pending item is complete when a version exists carrying its
    provenance digest. The item is still reported, with the version it resolved
    to, rather than being hidden -- a registration that completed is a fact
    about the authorship, not a row to erase.
    """

    pending_id: str
    library_strategy_id: str
    design_id: str
    campaign_id: str
    candidate_id: str
    provenance_sha256: str
    authored_source_sha256: str
    missing_metadata: tuple[str, ...]
    reason: str
    created_at_utc: str
    resolved_version_id: str | None

    def to_document(self) -> dict[str, object]:
        return {
            "authored_source_sha256": self.authored_source_sha256,
            "campaign_id": self.campaign_id,
            "candidate_id": self.candidate_id,
            "created_at_utc": self.created_at_utc,
            "design_id": self.design_id,
            "library_strategy_id": self.library_strategy_id,
            "missing_metadata": list(self.missing_metadata),
            "pending_id": self.pending_id,
            "provenance_sha256": self.provenance_sha256,
            "reason": self.reason,
            "resolved_version_id": self.resolved_version_id,
        }

    @classmethod
    def from_record(
        cls, record: LibraryRegistrationPendingRecord, *, resolved_version_id: str | None
    ) -> LibraryPendingView:
        return cls(
            pending_id=record.pending_id,
            library_strategy_id=record.library_strategy_id,
            design_id=record.design_id,
            campaign_id=record.campaign_id,
            candidate_id=record.candidate_id,
            provenance_sha256=record.provenance_sha256,
            authored_source_sha256=record.authored_source_sha256,
            missing_metadata=record.missing_metadata,
            reason=record.reason,
            created_at_utc=record.created_at_utc,
            resolved_version_id=resolved_version_id,
        )


@dataclass(frozen=True, slots=True)
class LibraryStrategyView:
    """One library strategy: its stable identity, versions and pending items.

    `name`/`description`/`created_at_utc` are `None` when the strategy exists
    ONLY as a pending registration -- a resolved authorship whose human name is
    still unconfirmed has no `strategy_library_strategies` row yet, and
    inventing one would be exactly the guessed metadata the feature forbids.
    Reporting the grouping with the gap visible is the honest projection.
    """

    library_strategy_id: str
    name: str | None
    description: str | None
    created_at_utc: str | None
    versions: tuple[LibraryVersionView, ...]
    pending_registrations: tuple[LibraryPendingView, ...]

    def to_document(self, *, summary: bool = False) -> dict[str, object]:
        return {
            "created_at_utc": self.created_at_utc,
            "description": self.description,
            "library_strategy_id": self.library_strategy_id,
            "name": self.name,
            "pending_registrations": [
                item.to_document() for item in self.pending_registrations
            ],
            "versions": ([{
                "version_id": item.version_id, "library_strategy_id": item.library_strategy_id,
                "created_at_utc": item.created_at_utc, "manifest_sha256": item.manifest_sha256,
                "source_sha256": item.source_sha256,
            } for item in self.versions] if summary else [
                item.to_document() for item in self.versions
            ]),
        }


@dataclass(frozen=True, slots=True)
class LibraryEvaluationLinkView:
    """One reuse of one version in one market evaluation, as persisted."""

    evaluation_link_id: str
    version_id: str
    manifest_sha256: str
    campaign_id: str | None
    design_id: str | None
    candidate_id: str | None
    symbol: str | None
    timeframe: str | None
    effective_inputs: Mapping[str, object]
    native_result_reference: str | None
    created_at_utc: str

    def to_document(self) -> dict[str, object]:
        return {
            "campaign_id": self.campaign_id,
            "candidate_id": self.candidate_id,
            "created_at_utc": self.created_at_utc,
            "design_id": self.design_id,
            "effective_inputs": dict(self.effective_inputs),
            "evaluation_link_id": self.evaluation_link_id,
            "manifest_sha256": self.manifest_sha256,
            "native_result_reference": self.native_result_reference,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "version_id": self.version_id,
        }


@dataclass(frozen=True, slots=True)
class LibraryVersionDetailView:
    """One version's full read-only dossier: contract, checks and evaluations."""

    strategy: LibraryStrategyView
    version: LibraryVersionView
    evidence: tuple[LibraryEvidenceView, ...]
    evaluation_links: tuple[LibraryEvaluationLinkView, ...]

    def to_document(self) -> dict[str, object]:
        return {
            "evaluation_links": [item.to_document() for item in self.evaluation_links],
            "evidence": [item.to_document() for item in self.evidence],
            "strategy": self.strategy.to_document(),
            "version": self.version.to_document(),
        }


@dataclass(frozen=True, slots=True)
class StrategyReusePreview:
    """The read-only compatibility verdict for one proposed reuse.

    EXECUTION IS ALLOWED ONLY WHEN BOTH HOLDS, and the two halves are
    deliberately separate facts:

    - `status == "compatible"` -- every criterion found an authority that
      agrees. An `unknown` criterion is not agreement (`unknown never
      executable`);
    - `qualified` -- the version's own chain records `passed` for all four
      native checks. A version can be perfectly compatible with an evaluation
      and still be non-executable because nothing observed it running.

    This type never dispatches anything: it is the answer to a question, and
    the authorized workflow that follows is somebody else's authority.
    """

    version_id: str | None
    library_strategy_id: str | None
    manifest_sha256: str | None
    provenance_sha256: str | None
    source_sha256: str | None
    criteria: tuple[PreviewCriterion, ...]
    qualification: TechnicalQualification | None
    requested: Mapping[str, object]

    @property
    def status(self) -> str:
        """`incompatible` outranks `unknown`; `compatible` needs every criterion."""
        for criterion in self.criteria:
            if criterion.status == "incompatible":
                return "incompatible"
        for criterion in self.criteria:
            if criterion.status == "unknown":
                return "unknown"
        return "compatible"

    @property
    def qualified(self) -> bool:
        """Whether every native check of this version recorded `passed`."""
        return self.qualification is not None and self.qualification.qualified

    @property
    def executable(self) -> bool:
        """`True` only for a compatible AND technically qualified version."""
        return self.status == "compatible" and self.qualified

    @property
    def blockers(self) -> tuple[str, ...]:
        """Every reason execution is refused, in canonical order.

        Criteria in `LIBRARY_PREVIEW_CRITERIA` order first, then the technical
        qualification -- so the first entry is the first thing a caller should
        fix, and a reader never has to reconstruct the order from the code.
        """
        reasons: list[str] = []
        for criterion in self.criteria:
            if criterion.status != "compatible":
                reasons.append(f"{criterion.name}: {criterion.status} -- {criterion.reason}")
        if not self.qualified:
            reasons.append(f"technical_qualification: {self._qualification_summary()}")
        return tuple(reasons)

    @property
    def blocked_reason(self) -> str | None:
        """The first blocker, or `None` when the version is executable."""
        blockers = self.blockers
        return blockers[0] if blockers else None

    def _qualification_summary(self) -> str:
        if self.qualification is None:
            return (
                "unavailable -- this version records no provenance digest, so no native "
                "observation can be attributed to it"
            )
        states = ", ".join(
            f"{check.check_kind}={check.state}" for check in self.qualification.checks
        )
        return (
            "not all native checks reported passed ("
            + states
            + "); a version is retained and readable while it stays non-eligible"
        )

    def criterion(self, name: str) -> PreviewCriterion:
        """One criterion by name; refuses a name outside the closed set."""
        if name not in LIBRARY_PREVIEW_CRITERIA:
            raise StrategyLibraryPreviewContractError(
                f"criterion name {name!r} is not one of "
                + ", ".join(LIBRARY_PREVIEW_CRITERIA)
            )
        for criterion in self.criteria:
            if criterion.name == name:
                return criterion
        raise StrategyLibraryPreviewContractError(
            f"this preview carries no {name!r} criterion; every preview reports all of "
            + ", ".join(LIBRARY_PREVIEW_CRITERIA)
        )

    def to_document(self) -> dict[str, object]:
        return {
            "blocked_reason": self.blocked_reason,
            "blockers": list(self.blockers),
            "criteria": [criterion.to_document() for criterion in self.criteria],
            "executable": self.executable,
            "library_strategy_id": self.library_strategy_id,
            "manifest_sha256": self.manifest_sha256,
            "provenance_sha256": self.provenance_sha256,
            "qualified": self.qualified,
            "requested": dict(self.requested),
            "source_sha256": self.source_sha256,
            "status": self.status,
            "technical_qualification": (
                None if self.qualification is None else self.qualification.to_document()
            ),
            "version_id": self.version_id,
        }


# --- The read-only service ----------------------------------------------


class StrategyLibraryPreviewService:
    """Read-only projections over the published library.

    Constructed from the database connection and the two APPLICATION-selected
    roots the version's own artifacts were published and built against: the
    managed artifact root that holds the retained source blobs, and the audited
    kernel root. Neither is ever a request argument.

    No clock, no connection to MT5, no workspace and no writer: every method
    here is a read, which is what makes `preview_reuse()` safe to call from a
    surface that must not be able to change anything.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        artifact_root: str | Path,
        kernel_root: str | Path,
        durable_authority=None,
    ) -> None:
        self._conn = conn
        self._artifact_root = Path(artifact_root)
        self._kernel_root = Path(kernel_root)
        self._durable = durable_authority
        self._artifacts = StrategyLibraryArtifactStore(self._artifact_root)
        self._library = StrategyLibrary(conn, artifacts=self._artifacts)
        self._repository: StrategyLibraryRepository = self._library.repository
        self._publication = StrategyLibraryPublicationRepository(conn)

    @property
    def artifact_root(self) -> Path:
        """The managed artifact root this preview verifies retained source against."""
        return self._artifact_root

    @property
    def kernel_root(self) -> Path:
        """The audited kernel root this preview re-hashes pinned dependencies from."""
        return self._kernel_root

    # -- library projections ----------------------------------------------

    def list_library(self, *, summary: bool = False) -> tuple[LibraryStrategyView, ...]:
        """Every library strategy, including the ones that are only pending.

        A pending registration is written BEFORE any version exists and does
        not create a `strategy_library_strategies` row, so a projection built
        from strategy rows alone would hide the most actionable state in the
        library: an authorship that is retained but not yet published. Those
        grouping ids are therefore reported with `name`/`description`/`created_at_utc`
        as `None` -- the gap made visible rather than filled with a guess.

        DURABLE DISCOVERY (T3b), only with a durable authority. Every version the
        authority names and this database does not hold with native evidence is
        projected from its verified durable source, with the same precedence the
        preview uses (`resolve_version_source`, inspection mode): a catalog row a
        materialization installed is shown with its durable qualification, and a
        durable-only version (and, when needed, its strategy) is appended after the
        local entries. A version whose durable proof is pending is listed with no
        current qualification. Nothing is imported or written, and an entry that
        cannot be authenticated refuses the whole listing rather than vanishing.
        """
        strategies = list(self._repository.list_strategies())
        pending = self._publication.list_pending_registrations()
        resolved = self._version_ids_by_provenance()
        versions_by_strategy: dict[str, tuple[LibraryVersionView, ...]] = {}
        for record in strategies:
            versions_by_strategy[record.library_strategy_id] = tuple(
                self._build_version_view(item, None, ()) if summary else self._version_view(item)
                for item in self._repository.list_versions(record.library_strategy_id)
            )
        if self._durable is not None:
            strategies += (self._discover_durable_summary(versions_by_strategy) if summary
                           else self._discover_durable(versions_by_strategy))
        pending_by_strategy: dict[str, list[LibraryPendingView]] = {}
        for item in pending:
            pending_by_strategy.setdefault(item.library_strategy_id, []).append(
                LibraryPendingView.from_record(
                    item, resolved_version_id=resolved.get(item.provenance_sha256)
                )
            )
        order = [record.library_strategy_id for record in strategies]
        for identifier in pending_by_strategy:
            if identifier not in order:
                order.append(identifier)
        by_identifier = {record.library_strategy_id: record for record in strategies}
        views: list[LibraryStrategyView] = []
        for identifier in order:
            record = by_identifier.get(identifier)
            views.append(
                LibraryStrategyView(
                    library_strategy_id=identifier,
                    name=None if record is None else record.name,
                    description=None if record is None else record.description,
                    created_at_utc=None if record is None else record.created_at_utc,
                    versions=versions_by_strategy.get(identifier, ()),
                    pending_registrations=tuple(pending_by_strategy.get(identifier, ())),
                )
            )
        return tuple(views)

    def version_qualified(self, version_id: str, *, library_strategy_id: str) -> bool:
        """Inspect only the named version, without projecting other strategies."""
        try:
            source = resolve_version_source(
                self._conn, version_id, repository=self._repository,
                publication=self._publication, durable=self._durable, inspect=True,
            )
        except SourceResolutionRefusedError as exc:
            raise StrategyLibraryPreviewRefusedError(str(exc)) from exc
        if source is None or source.version.library_strategy_id != library_strategy_id:
            raise StrategyLibraryPreviewNotFoundError("version is not registered for this strategy")
        return bool(not source.pending and source.qualification and source.qualification.qualified)

    def get_version(
        self, version_id: str, *, library_strategy_id: str | None = None
    ) -> LibraryVersionDetailView:
        """One version's full dossier, or a typed not-found refusal.

        The optional `library_strategy_id` is the route's own consistency check:
        a request path that names strategy A and version B is a lookup miss, not
        a projection of B.

        With a durable authority (T3b), a version this database does not hold
        with native evidence is described from its verified durable source: the
        evidence is the SOURCE's own proof (never this RUN's validation), and the
        evaluation links are this database's own. Source qualification is not
        executability for a new RUN; only `preview_reuse()` answers that.
        """
        version_key = _require_identifier(version_id, field_name="version_id")
        strategy_key = (
            None
            if library_strategy_id is None
            else _require_identifier(library_strategy_id, field_name="library_strategy_id")
        )
        record = self._repository.get_version(version_key)
        if self._durable is not None and (
            record is None or not self._publication.list_technical_evidence(version_key)
        ) and version_key in self._durable_version_ids():
            source = self._inspect(version_key)
            if source.origin == "durable":
                return self._durable_detail(source, strategy_key)
        if record is None:
            raise StrategyLibraryPreviewNotFoundError(
                f"library version {version_key!r} is not registered"
            )
        if strategy_key is not None and record.library_strategy_id != strategy_key:
            raise StrategyLibraryPreviewNotFoundError(
                f"library version {version_key!r} belongs to strategy "
                f"{record.library_strategy_id!r}, not to the named strategy "
                f"{strategy_key!r}"
            )
        strategy = self._strategy_view(record.library_strategy_id)
        return LibraryVersionDetailView(
            strategy=strategy,
            version=self._version_view(record),
            evidence=tuple(
                LibraryEvidenceView.from_record(item)
                for item in self._publication.list_technical_evidence(version_key)
            ),
            evaluation_links=tuple(
                self._link_view(item)
                for item in self._repository.list_evaluation_links(version_key)
            ),
        )

    # -- durable discovery (T3b) --------------------------------------------

    def _durable_version_ids(self) -> tuple[str, ...]:
        from rtb.strategy_library.authority import DurableAuthorityError

        try:
            return self._durable.version_ids()
        except (DurableAuthorityError, OSError) as exc:
            raise StrategyLibraryPreviewRefusedError(
                "the durable library authority cannot be enumerated "
                f"({type(exc).__name__}); nothing is listed rather than an incomplete library"
            ) from exc

    def _inspect(self, version_id: str) -> ResolvedVersionSource:
        """The INSPECTION source of one version (list and detail only, never admission)."""
        try:
            source = resolve_version_source(
                self._conn, version_id, repository=self._repository,
                publication=self._publication, durable=self._durable, inspect=True)
        except SourceResolutionRefusedError as exc:
            raise StrategyLibraryPreviewRefusedError(str(exc)) from exc
        if source is None:
            raise StrategyLibraryPreviewRefusedError(
                f"library version {version_id!r} is named by the durable authority but cannot "
                "be resolved; nothing is listed rather than an incomplete library")
        return source

    def _source_view(self, source: ResolvedVersionSource) -> LibraryVersionView:
        """One version view from ONE resolved source (pending: no current qualification)."""
        return self._build_version_view(
            source.version, None if source.pending else source.qualification, source.evidence)

    def _discover_durable_summary(
        self, versions_by_strategy: dict[str, tuple[LibraryVersionView, ...]]
    ) -> list[LibraryStrategyRecord]:
        """Read durable immutable identity only. Never derive or advertise eligibility."""
        from rtb.strategy_library.authority import DurableAuthorityError

        local_ids = frozenset(
            view.version_id
            for views in versions_by_strategy.values()
            for view in views
            if self._conn.execute(
                "SELECT EXISTS(SELECT 1 FROM strategy_library_technical_evidence "
                "WHERE version_id = ?)", (view.version_id,),
            ).fetchone()[0]
        )
        try:
            identities = self._durable.catalogue_identities(exclude_version_ids=local_ids)
        except (DurableAuthorityError, OSError) as exc:
            raise StrategyLibraryPreviewRefusedError(
                f"durable catalogue identity cannot be verified ({type(exc).__name__})"
            ) from exc
        added: dict[str, LibraryStrategyRecord] = {}
        for strategy, version in sorted(identities, key=lambda pair: (
            pair[1].created_at_utc, pair[1].version_id,
        )):
            local = self._repository.get_version(version.version_id)
            identifier = strategy.library_strategy_id
            local_strategy = self._repository.get_strategy(identifier)
            if (
                (local is not None and _columns(local) != _columns(version))
                or (local_strategy is not None and _columns(local_strategy) != _columns(strategy))
            ):
                raise StrategyLibraryPreviewRefusedError(
                    "local and durable catalogue identities disagree"
                )
            if local is not None:
                continue  # The signed identity agrees with the installed metadata.
            if identifier not in versions_by_strategy:
                added[identifier] = strategy
            versions_by_strategy[identifier] = versions_by_strategy.get(identifier, ()) + (
                self._build_version_view(version, None, ()),
            )
        return sorted(added.values(), key=lambda item: (
            item.created_at_utc, item.library_strategy_id,
        ))

    def _discover_durable(
        self, versions_by_strategy: dict[str, tuple[LibraryVersionView, ...]]
    ) -> list[LibraryStrategyRecord]:
        """Align installed rows and append durable-only versions; return new strategies."""
        durable_ids = self._durable_version_ids()
        if not durable_ids:
            return []
        local_ids: set[str] = set()
        for identifier, views in list(versions_by_strategy.items()):
            aligned = []
            for view in views:
                local_ids.add(view.version_id)
                if view.version_id in durable_ids and not (
                    self._publication.list_technical_evidence(view.version_id)
                ):
                    source = self._inspect(view.version_id)
                    if source.origin == "durable":
                        view = self._source_view(source)
                aligned.append(view)
            versions_by_strategy[identifier] = tuple(aligned)
        discovered: list[tuple[ResolvedVersionSource, LibraryVersionView]] = []
        for version_id in durable_ids:
            if version_id not in local_ids:
                source = self._inspect(version_id)
                discovered.append((source, self._source_view(source)))
        discovered.sort(key=lambda item: (item[1].created_at_utc, item[1].version_id))
        added: dict[str, LibraryStrategyRecord] = {}
        for source, view in discovered:
            identifier = view.library_strategy_id
            if identifier not in versions_by_strategy and identifier not in added:
                if source.strategy is None:
                    raise StrategyLibraryPreviewRefusedError(
                        f"durable library version {view.version_id!r} carries no strategy "
                        "identity; nothing is listed rather than an incomplete library")
                added[identifier] = source.strategy
            versions_by_strategy[identifier] = (
                versions_by_strategy.get(identifier, ()) + (view,))
        return sorted(added.values(), key=lambda item: (item.created_at_utc,
                                                         item.library_strategy_id))

    def _durable_detail(
        self, source: ResolvedVersionSource, strategy_key: str | None
    ) -> LibraryVersionDetailView:
        version_key = source.version.version_id
        identifier = source.version.library_strategy_id
        if strategy_key is not None and identifier != strategy_key:
            raise StrategyLibraryPreviewNotFoundError(
                f"library version {version_key!r} belongs to strategy "
                f"{identifier!r}, not to the named strategy {strategy_key!r}"
            )
        version = self._source_view(source)
        group = next(view for view in self.list_library()
                     if view.library_strategy_id == identifier)
        strategy = dataclasses.replace(group, versions=tuple(
            version if item.version_id == version_key else item for item in group.versions))
        return LibraryVersionDetailView(
            strategy=strategy,
            version=version,
            evidence=tuple(LibraryEvidenceView.from_record(item) for item in source.evidence),
            evaluation_links=tuple(
                self._link_view(item)
                for item in self._repository.list_evaluation_links(version_key)
            ),
        )

    # -- the preview itself ------------------------------------------------

    def preview_reuse(self, request: StrategyReuseRequest) -> StrategyReusePreview:
        """Measure one proposed evaluation against one published version.

        READ-ONLY, and that is checkable rather than asserted: every criterion
        is built from a SELECT or a hash of bytes that already exist, and this
        method has no code path that inserts, updates, publishes, launches or
        resolves an authorization.

        An absent `version_id` is answered rather than refused: with nothing
        selected, every criterion is `unknown` and `executable` is `False`, so
        a caller that is still choosing a version receives the honest state
        instead of an error.
        """
        if not isinstance(request, StrategyReuseRequest):
            raise StrategyLibraryPreviewContractError(
                "the preview requires a StrategyReuseRequest value"
            )
        if request.version_id is None:
            return self._unselected_preview(request)
        source = self.resolve_source(
            request.version_id, library_strategy_id=request.library_strategy_id
        )
        if source.origin == "local":
            self._strategy_view(source.version.library_strategy_id)  # unchanged local checks
        version = self._build_version_view(source.version, source.qualification, source.evidence)
        evidence = tuple(LibraryEvidenceView.from_record(item) for item in source.evidence)
        context = self._subject_context(evidence)
        criteria = (
            self._selection_criterion(request, version),
            self._source_integrity_criterion(version),
            self._kernel_dependencies_criterion(version),
            self._supported_inputs_criterion(request, version),
            self._timeframe_criterion(request, version),
            self._direction_criterion(request, source, version),
            self._profile_criterion(request),
            self._capital_criterion(request),
            self._risk_currency_criterion(request, context, source),
            self._volume_prerequisites_criterion(request, version, source),
        )
        return StrategyReusePreview(
            version_id=version.version_id,
            library_strategy_id=version.library_strategy_id,
            manifest_sha256=version.manifest_sha256,
            provenance_sha256=version.provenance_sha256,
            source_sha256=version.source_sha256,
            criteria=criteria,
            qualification=version.qualification,
            requested=request.to_document(),
        )

    def resolve_source(
        self, version_id: str, *, library_strategy_id: str | None = None
    ) -> ResolvedVersionSource:
        """The ONE verified source a preview judges (see `rtb.strategy_library.source_resolution`).

        Local history is read with the existing readers; a durable-only or
        imported-catalog version comes from the durable authority's default load
        and is refused (`StrategyLibraryPreviewRefusedError`) when its proof is
        pending or unverifiable. Read-only: nothing is installed or written.
        """
        version_key = _require_identifier(version_id, field_name="version_id")
        strategy_key = (
            None
            if library_strategy_id is None
            else _require_identifier(library_strategy_id, field_name="library_strategy_id")
        )
        try:
            source = resolve_version_source(
                self._conn, version_key, repository=self._repository,
                publication=self._publication, durable=self._durable)
        except SourceResolutionRefusedError as exc:
            raise StrategyLibraryPreviewRefusedError(str(exc)) from exc
        if source is None:
            raise StrategyLibraryPreviewNotFoundError(
                f"library version {version_key!r} is not registered"
            )
        if strategy_key is not None and source.version.library_strategy_id != strategy_key:
            raise StrategyLibraryPreviewNotFoundError(
                f"library version {version_key!r} belongs to strategy "
                f"{source.version.library_strategy_id!r}, not to the named strategy "
                f"{strategy_key!r}"
            )
        return source

    def _unselected_preview(self, request: StrategyReuseRequest) -> StrategyReusePreview:
        reason = (
            "no library version was selected, so this criterion could not be evaluated; a "
            "preview describes one exact immutable version or it describes nothing"
        )
        return StrategyReusePreview(
            version_id=None,
            library_strategy_id=None,
            manifest_sha256=None,
            provenance_sha256=None,
            source_sha256=None,
            criteria=tuple(
                PreviewCriterion(name=name, status="unknown", reason=reason)
                for name in LIBRARY_PREVIEW_CRITERIA
            ),
            qualification=None,
            requested=request.to_document(),
        )

    # -- criteria ----------------------------------------------------------

    @staticmethod
    def _selection_criterion(
        request: StrategyReuseRequest, version: LibraryVersionView
    ) -> PreviewCriterion:
        evidence = {
            "expected_manifest_sha256": request.expected_manifest_sha256,
            "manifest_sha256": version.manifest_sha256,
            "provenance_sha256": version.provenance_sha256,
            "source_sha256": version.source_sha256,
            "version_id": version.version_id,
        }
        if version.provenance_sha256 is None:
            return PreviewCriterion(
                name="selection",
                status="unknown",
                reason=(
                    "this version records no provenance digest, so the native authorship it "
                    "was published from cannot be identified and nothing about it may be "
                    "treated as reusable"
                ),
                evidence=evidence,
            )
        if request.expected_manifest_sha256 is None:
            return PreviewCriterion(
                name="selection",
                status="unknown",
                reason=(
                    "no expected manifest digest was supplied, so the selection is not pinned "
                    "to an immutable manifest; supply the digest a human confirmed to make the "
                    "selection checkable"
                ),
                evidence=evidence,
            )
        if request.expected_manifest_sha256 != version.manifest_sha256:
            return PreviewCriterion(
                name="selection",
                status="incompatible",
                reason=(
                    f"the requested selection pins manifest "
                    f"{request.expected_manifest_sha256}, but version {version.version_id} "
                    f"records immutable manifest {version.manifest_sha256}; the two identify "
                    "different content"
                ),
                evidence=evidence,
            )
        return PreviewCriterion(
            name="selection",
            status="compatible",
            reason=(
                "the requested manifest digest is this version's immutable manifest digest"
            ),
            evidence=evidence,
        )

    def _source_integrity_criterion(self, version: LibraryVersionView) -> PreviewCriterion:
        evidence = {
            "artifact_root_configured": True,
            "source_sha256": version.source_sha256,
            "version_id": version.version_id,
        }
        if not self._artifact_root.is_dir():
            return PreviewCriterion(
                name="source_integrity",
                status="unknown",
                reason=(
                    "the managed artifact root this surface is configured with is not a "
                    "readable directory, so the retained authored source cannot be verified "
                    "here; nothing else about the version is affected"
                ),
                evidence=evidence,
            )
        try:
            self._artifacts.verify_source(version.source_sha256)
        except StrategyLibraryArtifactMissingError:
            return PreviewCriterion(
                name="source_integrity",
                status="incompatible",
                reason=(
                    f"version {version.version_id} records retained source "
                    f"{version.source_sha256}, and the configured artifact store does not "
                    "contain that blob; a version whose bytes are unavailable cannot be "
                    "materialized"
                ),
                evidence=evidence,
            )
        except (StrategyLibraryArtifactIntegrityError, StrategyLibraryContractError) as exc:
            logger.error(
                "strategy library source integrity check failed for version %s: %s: %s",
                version.version_id,
                type(exc).__name__,
                exc,
            )
            return PreviewCriterion(
                name="source_integrity",
                status="incompatible",
                reason=(
                    "the retained authored source could not be verified against the digest "
                    f"this version records ({type(exc).__name__}): the artifact store is "
                    "missing, redirected, unreadable or altered. The underlying filesystem "
                    "diagnostic is logged rather than projected, because it names the location "
                    "the read failed on"
                ),
                evidence=evidence,
            )
        return PreviewCriterion(
            name="source_integrity",
            status="compatible",
            reason=(
                "the retained authored source is present and still hashes to the digest the "
                "version records"
            ),
            evidence=evidence,
        )

    def _kernel_dependencies_criterion(self, version: LibraryVersionView) -> PreviewCriterion:
        declared = version.dependencies
        evidence: dict[str, object] = {
            "declared_files": [item.path for item in declared.dependencies],
            "kernel_version": declared.kernel_version,
        }
        if not self._kernel_root.is_dir():
            return PreviewCriterion(
                name="kernel_dependencies",
                status="unknown",
                reason=(
                    "the audited kernel root this surface is configured with is not a readable "
                    "directory, so the version's pinned dependency digests cannot be re-checked "
                    "here"
                ),
                evidence=evidence,
            )
        observed: dict[str, object] = {}
        mismatches: list[str] = []
        missing: list[str] = []
        for dependency in declared.dependencies:
            name = _kernel_dependency_name(dependency.path)
            if name is None:
                mismatches.append(
                    f"{dependency.path} is outside the audited {_KERNEL_DEPENDENCY_PREFIX} "
                    "layout, so this version's dependency set cannot be the audited kernel"
                )
                continue
            path = self._kernel_root / name
            if not path.is_file():
                missing.append(dependency.path)
                observed[dependency.path] = None
                continue
            try:
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError as exc:
                return PreviewCriterion(
                    name="kernel_dependencies",
                    status="unknown",
                    reason=(
                        f"the pinned kernel dependency {dependency.path} could not be read "
                        f"({type(exc).__name__}), so its bytes cannot be compared"
                    ),
                    evidence=evidence,
                )
            observed[dependency.path] = digest
            if digest != dependency.sha256:
                mismatches.append(
                    f"{dependency.path} is {digest}, not the pinned {dependency.sha256}"
                )
        evidence["observed_files"] = observed
        if missing:
            return PreviewCriterion(
                name="kernel_dependencies",
                status="incompatible",
                reason=(
                    "this version pins kernel dependencies the configured audited kernel root "
                    "does not contain (" + ", ".join(sorted(missing)) + "); a pinned "
                    "dependency set is never silently upgraded or substituted"
                ),
                evidence=evidence,
            )
        if mismatches:
            return PreviewCriterion(
                name="kernel_dependencies",
                status="incompatible",
                reason=(
                    "the audited kernel under this surface does not match the dependency "
                    "digests this version was built against (" + "; ".join(mismatches) + ")"
                ),
                evidence=evidence,
            )
        return PreviewCriterion(
            name="kernel_dependencies",
            status="compatible",
            reason=(
                "every kernel dependency this version pins is present under the configured "
                "audited kernel root and still hashes to its pinned digest"
            ),
            evidence=evidence,
        )

    @staticmethod
    def _supported_inputs_criterion(
        request: StrategyReuseRequest, version: LibraryVersionView
    ) -> PreviewCriterion:
        contract = {item.name: item for item in version.supported_inputs}
        requested = dict(request.requested_inputs or {})
        evidence: dict[str, object] = {
            "contract": [
                _supported_input_document(item) for item in version.supported_inputs
            ],
            "requested": requested,
        }
        unknown = sorted(name for name in requested if name not in contract)
        if unknown:
            return PreviewCriterion(
                name="supported_inputs",
                status="incompatible",
                reason=(
                    f"inputs {', '.join(unknown)} are not part of this version's published "
                    "supported-input contract; a later evaluation may configure only what the "
                    "version declares"
                ),
                evidence=evidence,
            )
        if requested and not contract:
            return PreviewCriterion(
                name="supported_inputs",
                status="incompatible",
                reason=(
                    "this version's contract exposes no inputs, so no requested input can be "
                    "configured on it"
                ),
                evidence=evidence,
            )
        for name, item in contract.items():
            if item.required and name not in requested:
                return PreviewCriterion(
                    name="supported_inputs",
                    status="incompatible",
                    reason=(
                        f"this version's contract declares input {name!r} as required and the "
                        "requested evaluation does not supply it"
                    ),
                    evidence=evidence,
                )
            if name not in requested:
                continue
            value = requested[name]
            problem = _input_value_problem(item, value)
            if problem is not None:
                return PreviewCriterion(
                    name="supported_inputs",
                    status="incompatible",
                    reason=f"requested input {name!r}: {problem}",
                    evidence=evidence,
                )
        return PreviewCriterion(
            name="supported_inputs",
            status="compatible",
            reason=(
                "every requested input is declared by this version's contract, with the "
                "declared kind and inside the declared bounds; this preview does not establish "
                "that a target design's authoring adapter will dispatch an override"
                if requested
                else "no inputs were requested and this version's contract requires none"
            ),
            evidence=evidence,
        )

    def _timeframe_criterion(
        self, request: StrategyReuseRequest, version: LibraryVersionView
    ) -> PreviewCriterion:
        evidence: dict[str, object] = {
            "recorded_timeframe": version.subject_timeframe,
            "requested_timeframe": request.timeframe,
        }
        if request.timeframe is None:
            return PreviewCriterion(
                name="timeframe",
                status="compatible",
                reason=(
                    "the request declares no timeframe, so no timeframe claim is being made; "
                    "this version's recorded evaluation timeframe is "
                    f"{version.subject_timeframe!r} and a request that declares another one is "
                    "reported `unknown` rather than refused"
                ),
                evidence=evidence,
            )
        if version.subject_timeframe is None:
            return PreviewCriterion(
                name="timeframe",
                status="unknown",
                reason=(
                    "no native evidence context records a timeframe for this version, so its "
                    "verified timeframe cannot be established"
                ),
                evidence=evidence,
            )
        if request.timeframe == version.subject_timeframe:
            return PreviewCriterion(
                name="timeframe",
                status="compatible",
                reason=(
                    f"the requested timeframe {request.timeframe} is the timeframe this "
                    "version's own native evidence was observed on"
                ),
                evidence=evidence,
            )
        if version.qualified and request.timeframe in CAUSAL_TIMEFRAME_SECONDS:
            try:
                authored = self._artifacts.verify_source(version.source_sha256).decode("utf-8")
            except (
                StrategyLibraryArtifactMissingError, StrategyLibraryArtifactIntegrityError,
                StrategyLibraryContractError, UnicodeDecodeError,
            ):
                pass  # Missing or untrusted source never establishes portability.
            else:
                if timeframe_portable(authored):
                    return PreviewCriterion(
                        name="timeframe",
                        status="compatible",
                        reason=(
                            "the verified retained source establishes chart-relative portability "
                            f"to supported timeframe {request.timeframe}; this is not transferred "
                            "native qualification, and the target RUN must pass its own compile, "
                            "smoke, semantic and causal validation; this preview is neither mint "
                            "nor dispatch authority"
                        ),
                        evidence={
                            **evidence, "source_sha256": version.source_sha256,
                            "source_portability": "chart_relative_contract",
                            "target_native_validation_required": True,
                        },
                    )
        return PreviewCriterion(
            name="timeframe",
            status="unknown",
            reason=(
                f"this version's retained native evidence was observed on "
                f"{version.subject_timeframe}; no stored authority declares which timeframes "
                f"this version supports, so {request.timeframe} is unverified rather than "
                "refused"
            ),
            evidence=evidence,
        )

    def _direction_criterion(
        self,
        request: StrategyReuseRequest,
        source: ResolvedVersionSource,
        version: LibraryVersionView,
    ) -> PreviewCriterion:
        """Whether this version's OWN immutable records support the requested direction.

        FOUR AUTHORITIES, ALL OF THEM STORED, NONE OF THEM ASKED FOR BY THE
        CALLER: the write-once design's declaration, the declaration the
        version's published evidence context recorded, the persisted native
        semantic attestation of THIS provenance chain, and the design's own
        acceptance examples (which is how an example id is tied to a direction).

        READ-ONLY THROUGHOUT: every lookup is a SELECT or a decode of an
        already-stored document, and `declared_direction_authority()` is a pure
        function over those documents -- which is what keeps a direction verdict
        from being an action.

        A REQUEST THAT DECLARES NOTHING MAKES NO CLAIM, so the criterion is
        `compatible` with the version's declaration still disclosed as evidence:
        answering `unknown` there would be a verdict about a question nobody
        asked. That is the same rule every other criterion follows, and it is
        NOT a licence -- `executable` still requires the criteria for the
        evaluation the caller actually described.
        """
        design_id = source.original_design_id
        recorded = source.recorded_directions
        record_problem = source.design_binding_problem
        attestation_json: str | None = None
        attestation_design_id: str | None = None
        if source.attestation is not None:
            attestation_json = source.attestation.attestation_json
            attestation_design_id = source.attestation.design_id
        authority = declared_direction_authority(
            design_id=design_id,
            design_json=None if design_id is None else self._source_design(source, design_id),
            recorded_labels=recorded,
            attestation_json=attestation_json,
            attestation_design_id=attestation_design_id,
        )
        evidence: dict[str, object] = {
            "authority": authority.to_document(),
            "requested_direction": request.direction,
            "subject_symbol": version.subject_symbol,
            "subject_timeframe": version.subject_timeframe,
        }
        if record_problem is not None:
            return PreviewCriterion(
                name="direction",
                status="unknown",
                reason=record_problem,
                evidence=evidence,
            )
        if request.direction is None:
            return PreviewCriterion(
                name="direction",
                status="compatible",
                reason=(
                    "the request declares no direction, so no direction claim is being made; "
                    "this version's own records "
                    + authority.reason
                ),
                evidence=evidence,
            )
        if authority.labels is None:
            return PreviewCriterion(
                name="direction",
                status="unknown",
                reason=(
                    f"{request.direction} cannot be established from this library's own "
                    f"records: {authority.reason}"
                ),
                evidence=evidence,
            )
        if request.direction not in authority.labels:
            declared = ", ".join(authority.labels)
            return PreviewCriterion(
                name="direction",
                status="incompatible",
                reason=(
                    f"this version's immutable design declares {declared}, so "
                    f"{request.direction} is outside the scope that declaration covers: the "
                    "declaration is the authority on which directions this version is for, "
                    "and no evidence could widen it -- a version for a different direction "
                    "needs its own design, its own intent confirmation and its own native "
                    "verification"
                ),
                evidence=evidence,
            )
        verified = authority.verified_examples_for(request.direction)
        if verified:
            return PreviewCriterion(
                name="direction",
                status="compatible",
                reason=(
                    f"this version's immutable design declares {request.direction} and its "
                    f"native semantic run VERIFIED example(s) {', '.join(verified)} asserting "
                    f"it on {version.subject_symbol} {version.subject_timeframe} -- the "
                    "version's own original observed scope. That observation covers no other "
                    "market or timeframe: a different one needs its own full native "
                    "verification, and this is not a profitability or approval claim"
                ),
                evidence=evidence,
            )
        asserted = authority.examples_for(request.direction)
        if not asserted:
            return PreviewCriterion(
                name="direction",
                status="unknown",
                reason=(
                    f"this version declares {request.direction}, but none of the design's "
                    "acceptance examples asserts it (an example asserting the OPPOSITE "
                    "direction is not evidence for it), so no native VERIFIED example can "
                    "stand behind the declaration and no evaluation may be dispatched from it"
                ),
                evidence=evidence,
            )
        observed = ", ".join(
            f"{example_id}={authority.observed_verdict(example_id) or 'not observed'}"
            for example_id in asserted
        )
        return PreviewCriterion(
            name="direction",
            status="unknown",
            reason=(
                f"this version declares {request.direction} and its design asserts it on "
                f"example(s) {', '.join(asserted)}, but no native semantic verdict VERIFIED "
                f"any of them ({observed}; the native verdict source is "
                f"{authority.native_verdict_source}). The declaration alone proves nothing "
                "and is not executable -- the same rule that keeps a declared scale, a "
                "declared exposure ceiling and a declared exit expectation from becoming "
                "evidence"
            ),
            evidence=evidence,
        )

    def _design_document(self, design_id: str) -> str | None:
        """The write-once design document one version's evidence rows name, if present."""
        record = StrategyDesignRepository(self._conn).get(design_id)
        return None if record is None else record.design_json

    def _profile_criterion(self, request: StrategyReuseRequest) -> PreviewCriterion:
        """The selected profile's admissibility FOR THIS EVALUATION'S SCOPE.

        The scope is symbol, timeframe and the required evaluation-window set,
        and all three must be declared. `get_selectable()` treats each as an
        OPTIONAL filter, so a request that declares none of them would receive a
        `compatible` from a comparison that never happened -- the criterion would
        be reporting agreement on behalf of an authority nobody consulted. An
        evaluation is always run on a named market over a named window set, so
        the scope is an INPUT, not a filter: without it this is `unknown`.
        """
        evidence: dict[str, object] = {
            "profile_id": request.profile_id,
            "requested_symbol": request.symbol,
            "requested_timeframe": request.timeframe,
            "requested_windows": (
                None
                if request.evaluation_windows is None
                else _window_evidence(request.evaluation_windows)
            ),
        }
        if request.profile_id is None:
            return PreviewCriterion(
                name="profile",
                status="unknown",
                reason=(
                    "no stored execution profile was selected, so the account capital, its "
                    "currency and the symbol's volume contract cannot be established"
                ),
                evidence=evidence,
            )
        undeclared = [
            label
            for label, declared in (
                ("symbol", request.symbol is not None),
                ("timeframe", request.timeframe is not None),
                ("evaluation window", request.evaluation_windows is not None),
            )
            if not declared
        ]
        if undeclared:
            return PreviewCriterion(
                name="profile",
                status="unknown",
                reason=(
                    "the selected execution profile's admissibility can only be established "
                    "for an evaluation whose market and evaluation window are declared: "
                    + ", ".join(undeclared)
                    + " was not declared. The admission authority skips every scope argument "
                    "left unset, so agreement must not be reported on behalf of a comparison "
                    "that never ran"
                ),
                evidence=evidence,
            )
        windows = tuple(request.evaluation_windows or ())
        profiles = ExecutionProfileRepository(self._conn)
        try:
            record = profiles.get_selectable(
                request.profile_id,
                symbol=request.symbol,
                period=request.timeframe,
                windows=windows,
            )
        except ExecutionProfileSelectionError as exc:
            return PreviewCriterion(
                name="profile",
                status="incompatible",
                reason=(
                    "the selected stored execution profile is not admissible for this "
                    f"evaluation: {exc}"
                ),
                evidence=evidence,
            )
        evidence["profile_sha256"] = record.profile_sha256
        evidence["model"] = record.model
        evidence["evaluation_windows"] = _window_evidence(windows)
        values = _profile_values(record.profile_json, record.model)
        if values is not None:
            evidence["symbol"] = values.get("symbol")
            evidence["deposit"] = values.get("deposit")
            evidence["currency"] = values.get("currency")
            evidence["volume"] = {
                "maximum": values.get("volume_max"),
                "minimum": values.get("volume_min"),
                "step": values.get("volume_step"),
            }
            evidence["dataset_windows"] = _dataset_window_evidence(
                values.get("dataset_snapshot_json")
            )
        return PreviewCriterion(
            name="profile",
            status="compatible",
            reason=(
                "the selected stored execution profile is a current READY professional Model-4 "
                "profile admissible for the requested symbol, timeframe and evaluation window"
            ),
            evidence=evidence,
        )

    def _capital_criterion(self, request: StrategyReuseRequest) -> PreviewCriterion:
        values = self._selected_profile_values(request.profile_id)
        evidence: dict[str, object] = {
            "profile_deposit": None if values is None else values.get("deposit"),
            "requested_capital": request.requested_capital,
        }
        if values is None:
            return PreviewCriterion(
                name="capital",
                status="unknown",
                reason=(
                    "the deposited capital of the selected execution profile could not be "
                    "established, so no reference capital can be compared against it"
                ),
                evidence=evidence,
            )
        deposit = values.get("deposit")
        if not isinstance(deposit, (int, float)) or isinstance(deposit, bool):
            return PreviewCriterion(
                name="capital",
                status="unknown",
                reason=(
                    "the selected execution profile records no usable deposited capital"
                ),
                evidence=evidence,
            )
        if request.requested_capital is None:
            return PreviewCriterion(
                name="capital",
                status="compatible",
                reason=(
                    "no reference capital was requested; the selected profile's deposit "
                    f"({deposit}) is the capital authority for this evaluation"
                ),
                evidence=evidence,
            )
        if float(request.requested_capital) != float(deposit):
            return PreviewCriterion(
                name="capital",
                status="incompatible",
                reason=(
                    f"a reference capital of {request.requested_capital} conflicts with the "
                    f"selected profile's deposit {deposit}; the stored profile deposit is the "
                    "capital authority and a conflicting reference capital is rejected"
                ),
                evidence=evidence,
            )
        return PreviewCriterion(
            name="capital",
            status="compatible",
            reason="the requested reference capital is the selected profile's own deposit",
            evidence=evidence,
        )

    def _risk_currency_criterion(
        self,
        request: StrategyReuseRequest,
        context: Mapping[str, object] | None,
        source: ResolvedVersionSource,
    ) -> PreviewCriterion:
        if source.origin == "durable":
            # The account currency is bound by the ORIGIN campaign's execution
            # profile. A durable source carries it only as the signed fact the
            # authority attested from the origin at retain time (T4b2c); looking
            # the origin's public campaign id up in THIS RUN's database could
            # match an unrelated campaign, so without that fact it is unknown.
            account = source.authored_account
            authored, authored_reason = (None, (
                "the durable source of this version records no validated account currency, "
                "and the origin campaign is never looked up in this RUN's database"
            )) if account is None else (account.currency, "")
        else:
            authored, authored_reason = self._authored_currency(context)
        selected = self._selected_profile_values(request.profile_id)
        selected_currency = (
            None if selected is None else _text_or_none(selected.get("currency"))
        )
        evidence: dict[str, object] = {
            "authored_currency": authored,
            "authored_currency_unavailable_reason": authored_reason,
            "requested_currency": selected_currency,
        }
        if authored is None:
            return PreviewCriterion(
                name="risk_currency",
                status="unknown",
                reason=(
                    "the account currency this version's own evaluation was validated under "
                    f"could not be established ({authored_reason}); the version's risk and lot "
                    "bounds are account-currency quantities, so their meaning cannot be "
                    "carried to another account without it"
                ),
                evidence=evidence,
            )
        if selected_currency is None:
            return PreviewCriterion(
                name="risk_currency",
                status="unknown",
                reason=(
                    "no stored execution profile with an established account currency was "
                    "selected, so this evaluation's account currency is unknown and the two "
                    "are not assumed equal"
                ),
                evidence=evidence,
            )
        if authored != selected_currency:
            return PreviewCriterion(
                name="risk_currency",
                status="incompatible",
                reason=(
                    f"this version's own evaluation was validated under account currency "
                    f"{authored}, and the selected profile's account currency is "
                    f"{selected_currency}; the version's numeric risk and lot bounds are "
                    "account-currency quantities and no verified conversion exists, so they "
                    "are never reinterpreted as the other currency"
                ),
                evidence=evidence,
            )
        return PreviewCriterion(
            name="risk_currency",
            status="compatible",
            reason=(
                f"the selected profile's account currency {selected_currency} is the currency "
                "this version's own evaluation was validated under"
            ),
            evidence=evidence,
        )

    def _volume_prerequisites_criterion(
        self,
        request: StrategyReuseRequest,
        version: LibraryVersionView,
        source: ResolvedVersionSource,
    ) -> PreviewCriterion:
        declared = {
            item.name: item
            for item in version.supported_inputs
            if item.name in _LOT_INPUT_NAMES
        }
        # T3a: a contract that omits every lot input leaves the lot to be
        # INHERITED at the value the version's ORIGINAL immutable design pins
        # (materialization accepts nothing else), so that is the lot checked
        # here. Never the target's; `unknown` when no original design or no
        # positive pinned lot can be established.
        pinned: dict[str, float] = {}
        original: StrategyDesign | None = None
        if not declared:
            original = self._original_design_of(source)
            if original is not None:
                kernel = _kernel_input_values(original)
                pinned = {
                    name: float(kernel[name])  # type: ignore[arg-type]
                    for name in _LOT_INPUT_NAMES
                    if isinstance(kernel[name], float) and kernel[name] > 0.0  # type: ignore[operator]
                }
        values = self._selected_profile_values(request.profile_id)
        evidence: dict[str, object] = {
            "declared_lot_inputs": {
                name: _supported_input_document(item) for name, item in declared.items()
            },
            "profile_volume": (
                None
                if values is None
                else {
                    "maximum": values.get("volume_max"),
                    "minimum": values.get("volume_min"),
                    "step": values.get("volume_step"),
                }
            ),
            "requested_inputs": dict(request.requested_inputs or {}),
        }
        if pinned:
            evidence["pinned_lot_inputs"] = dict(pinned)
        if not declared and not pinned:
            if (original is not None
                    and original.risk.mode is PositionSizingMode.FIXED_CASH_RISK
                    and (original.risk.min_lot is not None or original.risk.max_lot is not None)):
                risk = original.risk
                evidence["cash_risk_bounds"] = {
                    "minimum": risk.min_lot, "maximum": risk.max_lot,
                }
                volume = None if values is None else _volume_bounds(values)
                if volume is None:
                    return PreviewCriterion(
                        name="volume_prerequisites", status="unknown",
                        reason="the selected profile has no usable volume contract for the "
                        "original cash-risk sizing envelope",
                        evidence=evidence,
                    )
                volume_min, volume_max, volume_step = map(lambda x: Decimal(str(x)), volume)
                lower = volume_min if risk.min_lot is None else max(
                    volume_min, Decimal(str(risk.min_lot)))
                upper = volume_max if risk.max_lot is None else min(
                    volume_max, Decimal(str(risk.max_lot)))
                first = None
                if lower <= upper:
                    steps = ((lower - volume_min) / volume_step).to_integral_value(
                        rounding=ROUND_CEILING)
                    first = volume_min + steps * volume_step
                fits = first is not None and first <= upper
                evidence["cash_risk_grid"] = {
                    "minimum": float(lower), "maximum": float(upper),
                    "first_admissible_volume": float(first) if fits else None,
                }
                return PreviewCriterion(
                    name="volume_prerequisites",
                    status="compatible" if fits else "incompatible",
                    reason=(
                        "the original cash-risk sizing envelope contains a broker-grid volume; "
                        "runtime cash-risk sizing still determines the volume and may refuse "
                        "a particular stop"
                        if fits else
                        "the original cash-risk sizing clamps and selected profile contain no "
                        "common broker-grid volume; no lot is rounded or invented"
                    ),
                    evidence=evidence,
                )
            return PreviewCriterion(
                name="volume_prerequisites",
                status="unknown",
                reason=(
                    "this version's published contract declares no lot bounds, so no volume "
                    "minimum, maximum or step can be checked against it"
                ),
                evidence=evidence,
            )
        volume = None if values is None else _volume_bounds(values)
        if volume is None:
            return PreviewCriterion(
                name="volume_prerequisites",
                status="unknown",
                reason=(
                    "the selected execution profile's symbol volume minimum, maximum and step "
                    "could not be established, so the version's declared lot bounds cannot be "
                    "checked against this account"
                ),
                evidence=evidence,
            )
        volume_min, volume_max, volume_step = volume
        problems: list[str] = []
        for name, lot in pinned.items():
            if lot < volume_min:
                problems.append(
                    f"the original immutable design's pinned {name} of {lot} is below this "
                    f"symbol contract's minimum volume {volume_min}; below-minimum lot means "
                    "no trade"
                )
            elif lot > volume_max:
                problems.append(
                    f"the original immutable design's pinned {name} of {lot} is above this "
                    f"symbol contract's maximum volume {volume_max}"
                )
            elif _off_grid_volume(lot, volume_min=volume_min, step=volume_step):
                problems.append(
                    f"the original immutable design's pinned {name} of {lot} is not on this "
                    f"symbol contract's volume grid (minimum {volume_min}, step "
                    f"{volume_step}); the pinned lot is never rounded"
                )
        for name, item in declared.items():
            # A non-positive declared floor is "no clamp", not a claim that a
            # lot below the broker minimum will be traded -- the frozen design
            # writes 0.0 when it declares no `min_lot` at all.
            if (
                item.minimum is not None
                and float(item.minimum) > 0.0
                and float(item.minimum) < volume_min
            ):
                problems.append(
                    f"{name} declares a lower bound of {item.minimum} below this symbol "
                    f"contract's minimum volume {volume_min}; a request in that range cannot "
                    "be honoured without rounding beyond the declared envelope"
                )
            if item.maximum is not None and float(item.maximum) > volume_max:
                problems.append(
                    f"{name} declares an upper bound of {item.maximum} above this symbol "
                    f"contract's maximum volume {volume_max}"
                )
        requested = dict(request.requested_inputs or {})
        for name in _LOT_INPUT_NAMES:
            item = declared.get(name)
            value = requested.get(name)
            if item is None or not isinstance(value, (int, float)) or isinstance(value, bool):
                continue
            if float(value) <= 0.0:
                continue
            if float(value) < volume_min:
                problems.append(
                    f"requested {name} of {value} is below this symbol contract's minimum "
                    f"volume {volume_min}; below-minimum lot means no trade, never a round up "
                    "beyond the approved ceiling"
                )
            elif float(value) > volume_max:
                problems.append(
                    f"requested {name} of {value} is above this symbol contract's maximum "
                    f"volume {volume_max}"
                )
            elif _off_grid_volume(float(value), volume_min=volume_min, step=volume_step):
                problems.append(
                    f"requested {name} of {value} is not on this symbol contract's volume "
                    f"grid (minimum {volume_min}, step {volume_step}); the broker fills only "
                    "grid volumes, and this projection does NOT round the lot to one because "
                    "the rounded size is a different position than the approved one -- a "
                    "round up would silently exceed the declared ceiling, so the request is "
                    "refused and the design or the requested value must be changed instead"
                )
        if problems:
            return PreviewCriterion(
                name="volume_prerequisites",
                status="incompatible",
                reason="; ".join(problems),
                evidence=evidence,
            )
        return PreviewCriterion(
            name="volume_prerequisites",
            status="compatible",
            reason=(
                "this version's declared lot bounds lie inside the selected profile's symbol "
                "volume contract"
                if declared
                else "the lot this version's original immutable design pins (the only lot an "
                "unexposed input may run at) lies on the selected profile's symbol volume "
                "contract"
            ),
            evidence=evidence,
        )

    def _original_design_of(self, source: ResolvedVersionSource) -> StrategyDesign | None:
        """The original immutable design the resolved source's own records bind, or `None`."""
        if source.design_binding_problem is not None or source.original_design_id is None:
            return None
        document = self._source_design(source, source.original_design_id)
        if document is None:
            return None
        try:
            return StrategyDesign.model_validate_json(document)
        except (ValueError, TypeError):
            return None

    def _source_design(self, source: ResolvedVersionSource, design_id: str) -> str | None:
        """The design document `design_id` names, from the resolved source only."""
        if design_id != source.original_design_id:
            return None
        return source.original_design_json

    def _original_design(self, version: LibraryVersionView) -> StrategyDesign | None:
        """The write-once design this version's own records bind, or `None`.

        The same binding rule as the direction criterion
        (`_version_bound_direction_record()`); any problem, an unregistered
        design or an unreadable document is `None`, never a substitute.
        """
        evidence_rows = self._publication.list_technical_evidence(version.version_id)
        design_id, _recorded, problem = _version_bound_direction_record(
            evidence_rows, version.provenance_sha256
        )
        if problem is not None or design_id is None:
            return None
        document = self._design_document(design_id)
        if document is None:
            return None
        try:
            return StrategyDesign.model_validate_json(document)
        except (ValueError, TypeError):
            return None

    # -- resolution internals ---------------------------------------------

    def _link_view(self, record: LibraryEvaluationLinkRecord) -> LibraryEvaluationLinkView:
        """One evaluation link with its PUBLIC native identities resolved.

        The row stores the campaign/candidate ROW ids, because those are the
        foreign keys the original evaluation named; an operator recognizes the
        public `20260923-...` identity, not row 7. Both resolutions are plain
        SELECTs through this service's own connection, and a row that no longer
        exists yields `None` rather than a fabricated key.
        """
        campaign_key: str | None = None
        if record.campaign_id is not None:
            row = self._conn.execute(
                "SELECT campaign_id FROM campaigns WHERE id = ?", (record.campaign_id,)
            ).fetchone()
            if row is not None:
                campaign_key = str(row[0])
        candidate_key: str | None = None
        if record.candidate_id is not None:
            row = self._conn.execute(
                "SELECT candidate_id FROM candidates WHERE id = ?", (record.candidate_id,)
            ).fetchone()
            if row is not None:
                candidate_key = str(row[0])
        return LibraryEvaluationLinkView(
            evaluation_link_id=record.evaluation_link_id,
            version_id=record.version_id,
            manifest_sha256=record.manifest_sha256,
            campaign_id=campaign_key,
            design_id=record.design_id,
            candidate_id=candidate_key,
            symbol=record.symbol,
            timeframe=record.timeframe,
            effective_inputs=_decoded_object(
                record.effective_inputs_json, field_name="evaluation effective inputs"
            ),
            native_result_reference=public_native_result_reference(
                record.native_result_reference
            ),
            created_at_utc=record.created_at_utc,
        )

    def _version_ids_by_provenance(self) -> dict[str, str]:
        resolved: dict[str, str] = {}
        for record in self._repository.list_strategies():
            for version in self._repository.list_versions(record.library_strategy_id):
                if version.provenance_sha256 is not None:
                    resolved.setdefault(version.provenance_sha256, version.version_id)
        return resolved

    def _strategy_view(self, library_strategy_id: str) -> LibraryStrategyView:
        for view in self.list_library():
            if view.library_strategy_id == library_strategy_id:
                return view
        raise StrategyLibraryPreviewNotFoundError(
            f"library strategy {library_strategy_id!r} is not registered"
        )

    def _version_view(self, record: LibraryVersionRecord) -> LibraryVersionView:
        qualification = local_version_qualification(self._publication, record)
        evidence_rows = self._publication.list_technical_evidence(record.version_id)
        return self._build_version_view(record, qualification, evidence_rows)

    @staticmethod
    def _build_version_view(
        record: LibraryVersionRecord,
        qualification: TechnicalQualification | None,
        evidence_rows: Sequence[LibraryTechnicalEvidenceRecord],
    ) -> LibraryVersionView:
        subject_symbol: str | None = None
        subject_timeframe: str | None = None
        if evidence_rows:
            context = _decoded_object(
                evidence_rows[-1].context_json, field_name="evidence context"
            )
            subject_symbol = _text_or_none(context.get("symbol"))
            subject_timeframe = _text_or_none(context.get("timeframe"))
        return LibraryVersionView(
            version_id=record.version_id,
            library_strategy_id=record.library_strategy_id,
            description=record.description,
            created_at_utc=record.created_at_utc,
            source_sha256=record.source_sha256,
            manifest_sha256=record.manifest_sha256,
            provenance_sha256=record.provenance_sha256,
            dependencies=record.manifest.dependencies,
            supported_inputs=record.manifest.supported_inputs,
            qualification=qualification,
            subject_symbol=subject_symbol,
            subject_timeframe=subject_timeframe,
        )

    @staticmethod
    def _subject_context(
        evidence: Sequence[LibraryEvidenceView],
    ) -> Mapping[str, object] | None:
        """The newest observed evidence context, which carries the native identities."""
        if not evidence:
            return None
        return evidence[-1].context

    def _selected_profile_values(self, profile_id: int | None) -> Mapping[str, object] | None:
        """The plain runtime values of one SELECTED stored profile, or `None`.

        `None` means "could not be established", which every caller reports as
        `unknown` rather than as a default: a legacy, malformed or superseded
        profile must not quietly supply a currency, a deposit or a volume
        contract to a compatibility verdict.
        """
        if profile_id is None:
            return None
        for projection in ExecutionProfileRepository(self._conn).list_stored():
            if projection.record.id != profile_id:
                continue
            if projection.readiness != "READY":
                return None
            return _profile_values(projection.record.profile_json, projection.record.model)
        return None

    def _authored_currency(
        self, context: Mapping[str, object] | None
    ) -> tuple[str | None, str]:
        """The account currency the version's OWN evaluation was validated under.

        Resolved from the native campaign the version's evidence context names
        by the ONE shared rule (`rtb.strategy_library.authored_account`), which
        the durable authority also attests at retain time. Every failure mode
        returns `(None, reason)` so the criterion can report `unknown` with the
        ACTUAL reason instead of a generic one.
        """
        account, reason = derive_authored_account(self._conn, context)
        return (None, reason) if account is None else (account.currency, "")


# --- Module-level helpers ------------------------------------------------


def _kernel_input_values(design: StrategyDesign) -> dict[str, object]:
    """The kernel-owned inputs one design's own fields configure.

    Derived from `AUTHORING_INPUT_NAMES` rather than from a local literal list:
    when the kernel-owned input set grows, this function must SAY SO (it raises)
    instead of quietly comparing an effective input set that is missing the new
    input -- the hand-kept enumeration is the one that always lags. Defined here,
    not in the materialization module, so the read-only preview (which may not
    import the writer) and the materialization share ONE definition.
    """
    fixed_lot_is_the_mode = design.risk.mode is PositionSizingMode.FIXED_LOT
    values: dict[str, object] = {
        "InpDiagnosticMode": False,
        "InpFixedLot": (
            float(design.risk.fixed_lot)
            if fixed_lot_is_the_mode and design.risk.fixed_lot is not None
            else 0.0
        ),
        "InpMaxPositions": design.execution.max_positions,
        "InpRiskPerTrade": (
            float(design.risk.risk_per_trade)
            if design.risk.risk_per_trade is not None
            else 0.0
        ),
    }
    missing = [name for name in AUTHORING_INPUT_NAMES if name not in values]
    if missing:
        raise StrategyLibraryPreviewError(
            "this build's kernel-owned input set has grown and this module has no effective "
            "value for " + ", ".join(missing) + "; refusing rather than comparing an "
            "incomplete effective input set"
        )
    return {name: values[name] for name in AUTHORING_INPUT_NAMES}


def public_native_result_reference(value: object) -> str | None:
    """One stored native result reference, projected WITHOUT a location.

    The reference is free text at the storage layer, so this projection is the
    only place that decides what a caller may see. A reference is forwarded
    verbatim only when it is a bounded, single-line ASCII TOKEN -- an identifier,
    a stage name or a digest, which is what a reference to a native result is
    meant to be. Anything else (a path separator, a Windows drive prefix,
    whitespace, non-ASCII text, an empty string or an unbounded length) becomes
    `REDACTED_NATIVE_RESULT_REFERENCE`, because the alternative is serving a
    filesystem location for an artifact no caller is authorized to reach.

    The redaction is deliberate rather than dropping the value to `None`: "a
    reference is recorded and withheld" is a different fact from "no reference
    was recorded", and a projection that cannot express the first would hide it.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        return REDACTED_NATIVE_RESULT_REFERENCE
    if not value or len(value) > _NATIVE_REFERENCE_MAX_LENGTH:
        return REDACTED_NATIVE_RESULT_REFERENCE
    if _NATIVE_REFERENCE_SEPARATOR.search(value) is not None:
        return REDACTED_NATIVE_RESULT_REFERENCE
    if _NATIVE_REFERENCE_DRIVE_PREFIX.search(value) is not None:
        return REDACTED_NATIVE_RESULT_REFERENCE
    if not value.isascii() or any(character.isspace() for character in value):
        return REDACTED_NATIVE_RESULT_REFERENCE
    return value


def _version_bound_direction_record(
    evidence_rows: Sequence[LibraryTechnicalEvidenceRecord],
    provenance_sha256: str | None,
) -> tuple[str | None, tuple[str, ...] | None, str | None]:
    """The design and direction declaration ONE version's own evidence rows bind.

    Returns `(design_id, recorded_declaration, problem)`. `problem` is a reason
    string when this version's own records cannot serve as an authority at all --
    no provenance digest to attribute anything to, rows that name different
    designs or different declarations, or a context that cannot be decoded. The
    caller reports that as `unknown` rather than choosing whichever row it
    happened to read first: a version whose own records disagree with themselves
    is exactly the state in which a borrowed example would look authentic.

    ONLY ROWS BINDING THIS VERSION'S PROVENANCE DIGEST ARE READ. The column is
    written on the same insert as the row and is checked against the version by
    migration 087's trigger and again by the storage writer, so a row left over
    from another chain can neither name the design nor contribute a declaration.

    THE DESIGN'S OWN DECLARATION IS NOT VERIFIED HERE -- this helper reports what
    was RECORDED, and `declared_direction_authority()` is the single place that
    compares it against the write-once design document.
    """
    if provenance_sha256 is None:
        return (
            None,
            None,
            (
                "this version records no provenance digest, so no native authorship and no "
                "design-level direction declaration can be attributed to it"
            ),
        )
    design_ids: set[str] = set()
    declarations: set[tuple[str, ...] | None] = set()
    for row in evidence_rows:
        if row.provenance_sha256 != provenance_sha256:
            continue
        design_ids.add(row.design_id)
        try:
            context = _decoded_object(row.context_json, field_name="evidence context")
        except StrategyLibraryPreviewError as exc:
            return None, None, (
                f"this version's own published evidence context cannot be read ({exc}), so the "
                "design it was published from and its direction declaration cannot be "
                "established"
            )
        recorded = context.get("declared_directions")
        if recorded is None:
            declarations.add(None)
            continue
        if (
            isinstance(recorded, (str, bytes))
            or not isinstance(recorded, Sequence)
            or not recorded
            or any(not isinstance(label, str) for label in recorded)
        ):
            return None, None, (
                "this version's own published evidence context records a direction "
                f"declaration that cannot be read ({recorded!r}), so nothing about its "
                "direction support can be established from this library's own records"
            )
        declarations.add(tuple(recorded))
    if not design_ids:
        return (
            None,
            None,
            (
                "no evidence row of this version binds its provenance chain, so the immutable "
                "design it was published from cannot be identified and nothing declares which "
                "directions it supports"
            ),
        )
    if len(design_ids) > 1 or len(declarations) > 1:
        return (
            None,
            None,
            (
                "this version's own evidence rows do not agree on one design and one "
                "direction declaration, so neither can be confirmed as the record it was "
                "published under"
            ),
        )
    return design_ids.pop(), declarations.pop(), None


def _window_evidence(
    windows: Sequence[tuple[str, str]] | None,
) -> list[dict[str, str]] | None:
    """A declared window set as an ordered, path-free evidence list."""
    if windows is None:
        return None
    return [{"end_utc": end, "start_utc": start} for start, end in windows]


def _off_grid_volume(value: float, *, volume_min: float, step: float) -> bool:
    """Whether a requested volume sits off the broker's volume grid.

    `volume_min` anchors the grid -- MT5 volumes are `min + n * step` -- and a
    `step` that is zero or negative declares no usable grid, which is reported
    as "cannot be checked" rather than as a guess. The comparison is a tolerance
    test, not an equality: `(0.03 - 0.01) / 0.01` is `2.0000000000000004` in
    binary floating point, and a lot that IS on the grid must not be refused
    for it.
    """
    if step <= 0.0:
        return False
    steps = (value - volume_min) / step
    return not math.isclose(steps, round(steps), rel_tol=0.0, abs_tol=1e-9)


def _decoded_object(document_json: object, *, field_name: str) -> Mapping[str, object]:
    """One stored canonical JSON object, decoded or refused.

    A row that cannot be decoded is a corrupted row, and reporting it as an
    empty mapping would let a projection quietly claim there is nothing to
    read. The storage layer already re-validates these digests on read, so this
    is the fail-closed step for a database altered underneath this codebase.
    """
    try:
        parsed = json.loads(document_json) if isinstance(document_json, str) else None
    except json.JSONDecodeError as exc:
        raise StrategyLibraryPreviewError(f"{field_name} is not decodable JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise StrategyLibraryPreviewError(f"{field_name} is not a JSON object")
    return parsed


def _kernel_dependency_name(path: object) -> str | None:
    """The kernel file name one pinned dependency path names, or `None`."""
    if not isinstance(path, str) or not path.startswith(_KERNEL_DEPENDENCY_PREFIX):
        return None
    name = path[len(_KERNEL_DEPENDENCY_PREFIX) :]
    if not name or "/" in name or "\\" in name or name != name.strip():
        return None
    return name


def _volume_bounds(values: Mapping[str, object]) -> tuple[float, float, float] | None:
    raw = [values.get("volume_min"), values.get("volume_max"), values.get("volume_step")]
    if any(
        isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
        for value in raw
    ):
        return None
    volume_min, volume_max, step = (float(value) for value in raw)  # type: ignore[arg-type]
    return volume_min, volume_max, step


def _dataset_window_evidence(snapshot: object) -> list[dict[str, object]] | None:
    """The evaluation dataset's windows and tick counts, as DISCLOSURE.

    Read-only and best-effort: the profile criterion's own admission
    (`get_selectable`) already re-parsed and admitted this manifest, so a
    failure here costs the evidence block and never the verdict. Tick VOLUME
    prerequisites live in this manifest -- the decisive-evaluation dataset a
    profile was captured against -- and not in cached tick-file existence.
    """
    if not isinstance(snapshot, str):
        return None
    try:
        manifest = parse_evaluation_dataset_manifest(snapshot, decisive=True)
    except (TypeError, ValueError):
        return None
    return [
        {"count": window.count, "end_utc": window.end_utc, "start_utc": window.start_utc}
        for window in manifest.windows
    ]


def _input_value_problem(item: LibrarySupportedInput, value: object) -> str | None:
    """Why one requested input value does not fit its declared contract.

    `None` means "no problem". The KIND check comes first, because comparing a
    string against a declared bound would be a different defect (`TypeError`)
    rather than a verdict.
    """
    if item.kind == "boolean":
        if not isinstance(value, bool):
            return f"the contract declares a boolean, and {value!r} is not one"
        return None
    if item.kind == "string":
        if not isinstance(value, str):
            return f"the contract declares a string, and {value!r} is not one"
        return None
    if item.kind == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            return f"the contract declares an integer, and {value!r} is not one"
    elif item.kind == "float":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return f"the contract declares a number, and {value!r} is not one"
        if not math.isfinite(float(value)):
            return "a non-finite value cannot be configured"
    else:
        return f"the contract declares kind {item.kind!r}, which is not a supported input kind"
    if item.minimum is not None and float(value) < float(item.minimum):
        return f"{value} is below the declared minimum {item.minimum}"
    if item.maximum is not None and float(value) > float(item.maximum):
        return f"{value} is above the declared maximum {item.maximum}"
    return None


def _supported_input_document(item: LibrarySupportedInput) -> dict[str, object]:
    if item.kind not in LIBRARY_INPUT_KINDS:  # pragma: no cover - storage validates on write
        raise StrategyLibraryPreviewError(
            f"supported input {item.name!r} declares kind {item.kind!r}, which is not one of "
            + ", ".join(LIBRARY_INPUT_KINDS)
        )
    return {
        "kind": item.kind,
        "maximum": item.maximum,
        "minimum": item.minimum,
        "name": item.name,
        "required": item.required,
    }
