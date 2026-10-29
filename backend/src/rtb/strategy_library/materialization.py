"""Confined materialization of one published library version's retained source
into a DRAFTED design's own workspace (feature `reusable-strategy-library`,
work unit T4b, part 1).

WHY THIS IS ITS OWN MODULE AND NOT PART OF `preview`. The preview module is
READ-ONLY in the strict sense, and that property is what lets the operator API
and the research MCP session project the library without holding a writer. The
materialization is the one operation in this package that WRITES A FILE, and
while it lived beside the preview it made the read-only module import
`rtb.flow.authoring` -- the write-capable authoring surface -- so a read of the
library loaded the writer graph and the read-only claim rested on a comment
rather than on an import list. The two are now separate modules with a
one-way dependency: this one imports the preview (to RE-MEASURE it), and
`preview` imports nothing from here. A caller that only reads the library
therefore cannot reach this module at all.

WHAT THIS IS. It copies a published version's retained authored source into a
DRAFTED design's own workspace, at the exact location the native authoring path
writes, so the EXISTING pipeline can run over a strategy a human already
reviewed instead of asking an LLM to author it again.

EACH PROPERTY BELOW IS ENFORCED RATHER THAN PROMISED (the list is the claim;
no count is restated here, because a hand-kept number stops covering the moment
a property is added):

- IT RE-EVALUATES AT THE MOMENT OF USE. `materialize()` re-runs
  `preview_reuse()` with a COMPLETE explicit request -- version, expected
  manifest digest, market, timeframe, direction, profile, capital, effective
  inputs and the whole required evaluation-window set -- and refuses anything
  that is not `executable`. `StrategyMaterializationRequest` cannot even be
  CONSTRUCTED from an incomplete declaration, because an omitted field is
  exactly what produces `unknown`, and nothing unknown may be materialized.
  A preview taken earlier is worth nothing here: the verdict is re-measured
  against the same storage, the same artifact root and the same kernel root,
  and only then may a byte be written.

- IT NEVER ACCEPTS SOURCE, A DIGEST TO TRUST, OR A PATH. The bytes come from
  the content-addressed managed store under the application-selected artifact
  root: the blob is RE-HASHED against the digest the version records, and the
  VERSION ROW itself is re-read and re-validated between the preview and the
  write, so a manifest or a blob that changed in that window fails closed
  instead of being materialized. No argument of this service or of the MCP
  tool that drives it can name a source, a location or a digest that is
  trusted rather than checked.

- THE DESTINATION IS DERIVED, NEVER SUPPLIED. The relpath is
  `<target StrategyDesign.strategy_id>.mq5` -- one bare filename, built from
  the design's own immutable slug -- and the write goes through
  `rtb.flow.authoring.write_project_file_exclusive`, whose confinement (a
  destination derived from the design's own persisted row, realpath
  containment under that design's `Experts/`, no symlink or junction
  component, never `Include/`, `.mq5` only, DRAFTED-only, inside the shared
  write lock) governs every byte it can create. That helper takes NO PATH
  ARGUMENT at all: the base asymmetry between the read surface
  (`Experts/<name>.mq5`) and the write surface (`<name>.mq5`) is not merely
  re-checked here, it is unexpressible.

- THE TARGET'S OWN DECLARATION MUST AGREE WITH THE EVALUATION. The design must
  be the BOUND campaign's, must still be DRAFTED, and must declare the
  requested symbol, timeframe and direction, with every requested input
  declared by the design's own frozen contract.

- THE TARGET'S DECLARED DIRECTION SET MUST BE THE SOURCE'S OWN, EXACTLY. The
  declared directions are part of the immutable design the version was
  published from, and the version's own native evidence covers only the
  directions that declaration named. A target that ADDS a direction -- the case
  this rule exists for, a LONG-only source becoming LONG+SHORT -- would run a
  direction no version ever described or verified; a target that REMOVES one
  declares a narrower strategy than the source it receives. The comparison is
  therefore SET EQUALITY against the version's ORIGINAL persisted design, and
  never the requested direction alone: `the target declares it` and `the
  version's own records verify it` are the preview's criteria for the ONE
  direction this evaluation asks for, and neither can see the directions nobody
  requested. A design that declares none -- the legacy shape -- stays blocked
  rather than being read as agreement with the other side.

- THE TARGET MUST IMPLEMENT THE VERSION'S OWN IMMUTABLE INTENT. The source
  that is written is FIXED, so a target design whose behaviour, signals,
  execution settings, risk MODE, required capabilities or parameter signature
  differ from the design the version was published from would run a strategy no
  version ever described. The intent is read from the version's OWN evidence
  rows, which bind the immutable `strategy_designs` document they were recorded
  against, and a version whose records cannot name that design is REFUSED
  (fail closed) rather than compared against nothing.
  THE MARKET IS THE ONE THING A REUSE MAY CHANGE, and only its DECLARED SYMBOL
  is exempt here: reusing the same logic on a new instrument is what this
  feature exists for. The timeframe is not compared against the original
  design's declaration because the PREVIEW already compares the requested
  timeframe with the version's OWN recorded evidence context and reports
  `unknown` -- never executable -- for a different one, so a second, weaker
  restatement of that rule here would be a second contract that could drift.
  NOTHING ABOUT THIS IS A PROFITABILITY CLAIM. The version's native
  observation covers the market and timeframe it was observed on and nothing
  else; `SAME_LOGIC_SOURCE_LABEL` states that on every result.

- THE COMPLETE EFFECTIVE INPUT SET IS COMPARED, NOT THE CALLER'S SUBSET. The
  inputs a run of the target design would actually configure are the design's
  own declared parameters at their DEFAULTS, plus the kernel-owned inputs
  derived from the design's own fields (`InpMaxPositions`, `InpDiagnosticMode`,
  `InpFixedLot` and `InpRiskPerTrade`, taken from `AUTHORING_INPUT_NAMES` so a
  kernel input added without an effective value RAISES here instead of being
  compared as absent), plus whatever the caller requested. Every one of them
  must be exposed by the version's published supported-input contract, or --
  when the contract omits it -- run at exactly the same-typed value the
  version's ORIGINAL immutable design pins (T3a; a different value, or a caller
  requesting an omitted input, is refused by name). Every entry of that
  contract must be resolvable from the target design and must fit the
  contract's declared kind and bounds. Anything else is REFUSED rather than
  ignored: the caller's requested subset alone would let a parameter the
  version never described (or a default outside the contract it did describe)
  reach a run unnoticed -- and the kernel-owned inputs are the half no caller
  ever names at all, since they follow from the design's own fields. A partial
  contract therefore grants no configurability beyond what it lists.

- AN EXISTING SOURCE IS NEVER OVERWRITTEN, AND THAT IS A PROPERTY OF THE
  CREATE RATHER THAN OF A CHECK. The target's file is read
  back through the confined read surface BEFORE anything is written. Bytes
  that differ from the retained original are refused -- authored content and a
  different version's source both live at that exact path, and neither may be
  replaced by a materialization. Bytes that are EQUAL make the call a verified
  NO-OP: the same result document is reported without touching the file, so a
  retry is idempotent by comparison rather than by rewriting. The comparison is
  over RAW BYTES (`read_project_file_bytes`), deliberately, because
  `Path.read_text()` applies universal-newline translation and a text
  comparison would call a `\\r\\n` file identical to `\\n` bytes.
  THAT READ IS A FAST PATH AND NOT THE GUARANTEE. Between it and the write a
  concurrent local writer could create the very file it looked for, so the
  write itself is an OS EXCLUSIVE CREATE (`O_CREAT|O_EXCL`): it either creates
  the file or it fails, and a failed create sends this service back through the
  confined reader for a byte comparison. Identical bytes are a verified no-op;
  anything else -- different bytes, an unreadable destination, or one that
  vanished in between -- refuses with NOTHING written. There is therefore no
  ordering of two writers at that path in which one silently replaces the
  other, and the destination is post-read and re-hashed against the version's
  own recorded digest afterwards, so the reported outcome is the VERIFIED
  state rather than whichever bytes this call believed it had produced.

WHAT IT ALSO PROVISIONS, AND WHY HERE RATHER THAN LATER. Native strategy
identity (`strategies` rows, and the globally unique `magic_number` they
allocate) is otherwise created at DRIVER START -- and the authoring
verification stages (`run_smoke`, `run_semantic`) happen EARLIER than any
drive. Provisioning at `freeze_and_mint` would therefore already be too late to
bind those runs. So a completed materialization is where a reuse acquires its
TARGET'S OWN identity: `StrategyReuseMagicAuthority` resolves (or allocates) the
`(strategy_id, version)` row through the existing
`resolve_strategy_identity()` rule and records ONE
`strategy_library_evaluation_links` row naming it -- the durable proof that
this design is a reuse of this version, and the value every later dispatch of
this candidate must run under. THE MAGIC IS NATIVE IDENTITY AND NOT PART OF THE
VERSION'S REUSABLE CONTRACT: see `StrategyReuseMagicAuthority` for why it is
deliberately absent from `AUTHORING_INPUT_NAMES` and from the effective-input
comparison above.

WHAT IT DELIBERATELY DOES NOT DO. It copies NO compiled `.ex5` and NO compile
receipt: both are properties of a DIFFERENT design's build, and a borrowed one
would let a candidate reach approval on evidence produced elsewhere.
`write_project_file` refuses any extension but `.mq5`, so the exclusion is
structural -- this service simply never reads or writes either file. It records
the evaluation link ONLY for the target design's own native identity and NO
native result: `native_result_reference` stays NULL, because no evaluation of
this target has happened yet. It also launches NOTHING: the runner/source-
selection half of work unit T4b is a separate step over the same materialized
bytes.

THE RESIDUAL, DISCLOSED. The preview, the re-check, the blob read and the
write are separate operations, so a concurrent local writer could in principle
swap a BLOB between the last hash of it and the write -- or replace the
destination AFTER the exclusive create succeeded. Neither window is closed by
construction, and neither is SILENT: the bytes written are hashed against the
version's recorded digest immediately before the write, the destination is
re-read and re-hashed immediately after it, and a disagreement refuses rather
than reporting a materialization. What the exclusive create makes impossible,
rather than merely detectable, is the destination being REPLACED: the file this
service writes is one it created, and a destination somebody else created first
-- before or during the call -- is compared and refused, never overwritten.
Either remaining swap would have to be made by something already able to write
the application's own managed artifact root or the design's own workspace -- the
same actor that could replace the source afterwards. The bytes this service
verifies are the bytes it hands to the writer, and the digest it reports is the
digest it read back from the destination.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from rtb.flow.authoring import (
    AuthoringWorkspace,
    ProjectSourceConflictError,
    read_project_file_bytes,
    write_project_file_exclusive,
)
from rtb.flow.errors import FlowError, ProjectFileNotFoundError
from rtb.flow.generation import DEFAULT_WORKSPACE_ROOT
from rtb.flow.models import StrategyDesign
from rtb.flow.verification import (
    TARGET_MAGIC_INPUT_NAME,
    build_authoring_input_map,
)
from rtb.orchestrator.bootstrap import resolve_strategy_identity
from rtb.storage.campaigns import CampaignRepository
from rtb.storage.db import transaction
from rtb.storage.repositories import Strategy, StrategyRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.storage.strategy_library import (
    LibrarySupportedInput,
    LibraryVersionRecord,
    StrategyLibrary,
    StrategyLibraryArtifactIntegrityError,
    StrategyLibraryArtifactMissingError,
    StrategyLibraryArtifactStore,
    StrategyLibraryConflictError,
    StrategyLibraryContractError,
    StrategyLibraryIntegrityError,
)
from rtb.strategy_library.models import declared_direction_labels
from rtb.strategy_library.preview import (
    StrategyLibraryPreviewContractError,
    StrategyLibraryPreviewError,
    StrategyLibraryPreviewService,
    StrategyReusePreview,
    StrategyReuseRequest,
    _input_value_problem,
    _kernel_input_values,
    _require_identifier,
)
from rtb.strategy_library.service import _frozen_input_contract
from rtb.strategy_library.source_resolution import ResolvedVersionSource

__all__ = [
    "DEFAULT_STRATEGY_VERSION",
    "SAME_LOGIC_SOURCE_LABEL",
    "StrategyLibraryMaterializationError",
    "StrategyLibraryMaterializationRefusedError",
    "StrategyLibraryMaterializationService",
    "StrategyMagicBinding",
    "StrategyMagicBindingRefusedError",
    "StrategyMagicBindingUnknownDesignError",
    "StrategyMaterializationRequest",
    "StrategyMaterializationResult",
    "StrategyReuseMagicAuthority",
]

# The private helpers this module imports from the READ-ONLY sibling are
# imported on purpose rather than copied: `_input_value_problem` is the single
# implementation of "does this value fit this declared input",
# `_require_identifier` is the single implementation of "is this a legal
# identifier to look up and echo", and `_version_bound_direction_record` is the
# single implementation of "which design and declaration does this version's own
# evidence bind". A second copy here is exactly the drift this feature keeps
# refusing, and importing them points the dependency the safe way (the writer
# depends on the reader). The same rationale governs `_frozen_input_contract`
# and the kernel-owned input name tuple from `service`.

logger = logging.getLogger("rtb.strategy_library.materialization")

SAME_LOGIC_SOURCE_LABEL = (
    "same-logic reuse: the written bytes are the library version's retained source, unmodified, "
    "so the target design runs the SAME strategy logic. The version's own native observation "
    "covers only the market and timeframe it was validated on -- this is not a cross-market "
    "profitability, approval or universal-support claim, and the target's own compile, static, "
    "smoke, semantic and native pipeline checks remain required."
)
"""The EXPLICIT label every materialization result carries.

Why a label rather than a sentence in a docstring: `StrategyMaterializationResult`
is the artifact a caller reads and echoes, and the one thing a reuse must never
be read as is a transfer of the market result the version was observed with.
The label describes the SOURCE as the same LOGIC, states what the observation
actually covered, and refuses all three of the claims a reader could otherwise
infer -- profitability, approval and general support.
"""


class StrategyLibraryMaterializationError(StrategyLibraryPreviewError):
    """Base class for a refused materialization."""


class StrategyLibraryMaterializationRefusedError(StrategyLibraryMaterializationError):
    """A materialization the library refused, having written nothing.

    The message is a REFUSAL and never a raw diagnostic: the write sandbox's
    path refusals name the location they refused, so the underlying error is
    logged server-side and only its KIND is projected here -- the same rule the
    preview's source-integrity criterion follows for the same reason. The two
    refusals this service composes ITSELF (an occupied destination, and a
    destination that is no longer the retained source) name the design, the bare
    filename and the version instead, and never a full path.
    """


_MATERIALIZATION_REQUIRED_DECLARATION: tuple[str, ...] = (
    "version_id",
    "expected_manifest_sha256",
    "symbol",
    "timeframe",
    "direction",
    "profile_id",
    "requested_capital",
    "requested_inputs",
    "evaluation_windows",
)
"""Every field a reuse declaration must carry before it may be MATERIALIZED.

A preview answers an incomplete question honestly (`unknown`); a materialization
cannot write anything under an unproven one, so the missing fields are refused
by NAME instead of becoming another `unknown` nobody re-reads.
"""

_INTENT_COMPONENTS: tuple[str, ...] = (
    "behavior",
    "signals",
    "execution",
    "risk_mode",
    "capabilities",
    "parameter_signature",
)
"""The parts of a design's IMMUTABLE INTENT a reuse must reproduce EXACTLY.

Canonical order is what makes the refusal message deterministic and what makes
`_differing_intent_components()` a derived comparison rather than a hand-kept
list that could stop covering a component (the enumeration is iterated, never
restated as a boolean chain).

WHAT IS DELIBERATELY ABSENT, AND WHY:

- `market` -- the declared SYMBOL is the one thing a reuse may change
  (reusing one logic on a new instrument is the feature), and the TIMEFRAME is
  already the preview's own criterion against the version's recorded evidence
  context, so restating it here would be a second contract that could drift;
- `strategy_id` and `schema_version` -- identity and contract version, not
  intent;
- parameter DEFAULT, bounds, step and `optimizable` -- search policy, not
  logic: the source's `input` list is bound by NAME and TYPE, and a new market
  legitimately re-declares a range. The values that actually run are checked
  against the version's published contract by the effective-input rule below;
- `assumptions` and `acceptance_examples` -- the evidence PROCEDURE (which
  bars a native run asserts against), not the strategy's logic;
- `declared_directions` -- compared by `_require_direction_equivalence()`, which
  is a rule of its own rather than a component here: the refusal it produces has
  to say that the version's OWN native evidence covers exactly the directions
  its design declared, and a component name cannot carry that;
- `risk` amounts and lot clamps -- the evaluation's effective values, which the
  effective-input rule and the preview's volume criterion already bound. The
  risk MODE is compared, because it decides which input the source reads.
"""


@dataclass(frozen=True, slots=True)
class StrategyMaterializationRequest:
    """A COMPLETE reuse declaration plus the target design that receives it.

    `reuse` is the SAME typed request the preview consumes -- not a parallel
    shape -- so the two surfaces cannot disagree about what an evaluation
    declaration is. The wrapper only adds the target and enforces that nothing
    is `None`.

    `design_id` and `campaign_id` are IDENTIFIERS and never locations: the
    design's workspace is resolved from the application's own generation root
    by the native authoring path, which is what makes a traversal
    inexpressible here rather than merely refused.
    """

    reuse: StrategyReuseRequest
    design_id: str
    campaign_id: str

    def __post_init__(self) -> None:
        if not isinstance(self.reuse, StrategyReuseRequest):
            raise StrategyLibraryPreviewContractError(
                "a materialization requires a StrategyReuseRequest value"
            )
        missing = [
            name
            for name in _MATERIALIZATION_REQUIRED_DECLARATION
            if getattr(self.reuse, name) is None
        ]
        if missing:
            raise StrategyLibraryPreviewContractError(
                "a materialization requires a COMPLETE evaluation declaration, and this one "
                "omits "
                + ", ".join(missing)
                + "; an omitted field is what a preview reports as `unknown`, and nothing "
                "unknown may be materialized"
            )
        object.__setattr__(
            self, "design_id", _require_identifier(self.design_id, field_name="design_id")
        )
        object.__setattr__(
            self,
            "campaign_id",
            _require_identifier(self.campaign_id, field_name="campaign_id"),
        )


@dataclass(frozen=True, slots=True)
class StrategyMaterializationResult:
    """What a completed materialization reports: identities, digests, a count.

    NOT the source and NOT a location. A caller learns which version was
    materialized, which design received it, the BARE FILENAME it was written
    under, the digests of the exact bytes that were verified -- and, explicitly,
    what the reuse IS (`source_label`: the same LOGIC, not a transferred market
    result).
    """

    campaign_id: str
    design_id: str
    library_strategy_id: str
    version_id: str
    relpath: str
    bytes_written: int
    source_sha256: str
    manifest_sha256: str
    provenance_sha256: str | None
    target_strategy_id: str
    target_strategy_version: int
    target_magic_number: int
    evaluation_link_id: str
    source_label: str = SAME_LOGIC_SOURCE_LABEL

    def to_document(self) -> dict[str, object]:
        return {
            "bytes_written": self.bytes_written,
            "campaign_id": self.campaign_id,
            "design_id": self.design_id,
            "evaluation_link_id": self.evaluation_link_id,
            "library_strategy_id": self.library_strategy_id,
            "manifest_sha256": self.manifest_sha256,
            "provenance_sha256": self.provenance_sha256,
            "relpath": self.relpath,
            "source_label": self.source_label,
            "source_sha256": self.source_sha256,
            "target_magic_number": self.target_magic_number,
            "target_strategy_id": self.target_strategy_id,
            "target_strategy_version": self.target_strategy_version,
            "version_id": self.version_id,
        }


# --- Target-owned native identity (work unit T4b, part 2) ----------------
#
# THE PRE-DISPATCH HALF OF A REUSE. Source materialization writes the version's
# bytes into the target's workspace; this authority supplies the TARGET'S OWN
# native identity -- the `(strategy_id, version)` row and the globally unique
# `magic_number` it allocates -- and that identity is what every later tester
# dispatch of this candidate must run under.
#
# WHY IT CANNOT WAIT UNTIL THE DRIVE. Native identity is otherwise allocated at
# driver start, and `run_smoke`/`run_semantic` run BEFORE any drive. A reused
# candidate whose magic is still the retained source's own compiled default
# would therefore spend its authoring evaluations under another strategy's
# identity -- and a borrow that is only corrected at the first drive is not a
# binding at all.

DEFAULT_STRATEGY_VERSION = 1
"""The strategy version this authority binds a reused design's identity at.

It mirrors the value every drive path already defaults to
(`rtb.orchestrator.models.DriveRequest.strategy_version` and the launcher's
`--strategy-version` both default to 1), so a materialization's provisioning
and the later drive resolve the SAME `(strategy_id, version)` row instead of
allocating two identities for one design. It is NOT an inference: a drive that
names a different version is REFUSED (the row this authority resolves does not
exist at that version, or names a different magic), never silently repointed.
"""

_INPUT_MAGIC_NAME = TARGET_MAGIC_INPUT_NAME
"""The kernel-owned input that carries a design's own native identity.

Spelled as a literal HERE and deliberately NOT appended to
`AUTHORING_INPUT_NAMES`, which is the tuple `_effective_inputs()` derives the
effective map from -- and that map is compared against the released version's
PUBLISHED supported-input contract. The contract is part of a version's
immutable publication, so a name added to that comparison retroactively makes
every version published before it non-materializable (an outage over an
addition, not a guard), and the write-once rows cannot be rewritten to add the
entry. The magic is also not a property of the retained source at all: it is
the TARGET's identity, allocated per target design and per version, and it must
differ between two candidates that reuse one version. It therefore travels on
the DISPATCH side -- the effective inputs a run actually configures -- bound to
the `strategies` row rather than to the reusable contract.
"""


DEFAULT_LIBRARY_ARTIFACT_ROOT = DEFAULT_WORKSPACE_ROOT.parent / "strategy-library"
"""Where the library's retained source blobs live when no root was injected.

It is the SAME expression `rtb.mcp.session.DEFAULT_STRATEGY_LIBRARY_ROOT`
derives, and it exists here because the DISPATCH side of a reuse (the driver,
the research verification adapter) must read the reuse LINK -- a database row --
and the only sanctioned repository for that table is constructed with an
artifact store. NO BLOB IS EVER READ THROUGH THIS ROOT by this authority:
`get_evaluation_link()` is pure SQL, so a composition that relocated its blob
root still reads the same link rows from the same database, and a root that does
not exist on this machine is never opened. A store-free reader for
`strategy_library_evaluation_links` belongs in `rtb.storage.strategy_library` --
the one SQL surface for that table, outside this change's edit surface -- rather
than in a second implementation here.
"""


def _require_positive_magic(value: object, *, field: str) -> int:
    """A `long`-typed, positive strategy magic, or a refusal.

    `bool` is excluded explicitly: `True` is an `int` in Python, and a
    `magic_number` of `1` or `0` is exactly the shape a defaulted or
    placeholder value takes.
    """
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise StrategyMagicBindingRefusedError(
            f"{field} is {value!r}, and a target-owned strategy magic must be a positive "
            "integer; a missing, zero, negative or non-numeric magic is refused rather than "
            "defaulted, because the only other sources are the caller and the retained "
            "source's own compiled default, and neither may bind a dispatch"
        )
    return value


@dataclass(frozen=True, slots=True)
class StrategyMagicBinding:
    """The TARGET design's own native identity, as a pre-dispatch fact.

    The five fields are exactly the `strategies` row's own immutable identity
    columns. `magic_number` is the globally unique value THIS target owns -- not
    the retained source's default, and not anything a caller supplied.
    """

    strategy_id: str
    version: int
    magic_number: int
    symbol: str
    timeframe: str

    def require_matches(self, other: StrategyMagicBinding) -> None:
        """Refuse unless `other` is the SAME native identity, field by field."""
        fields = ("strategy_id", "version", "magic_number", "symbol", "timeframe")
        differing = [
            name for name in fields if getattr(self, name) != getattr(other, name)
        ]
        if differing:
            raise StrategyMagicBindingRefusedError(
                "the target-owned strategy identity a library reuse provisioned does not "
                "agree with the identity this dispatch is being driven under: "
                + ", ".join(differing)
                + " differ. A reused candidate runs only under the exact "
                "strategy/version/magic/symbol/timeframe its own design was provisioned "
                "with, so this dispatch is refused before any tester is reached"
            )

    def to_document(self) -> dict[str, object]:
        return {
            "magic_number": self.magic_number,
            "strategy_id": self.strategy_id,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "version": self.version,
        }


class StrategyMagicBindingRefusedError(StrategyLibraryMaterializationError):
    """A target-owned magic binding this library refused.

    Raised at BOTH ends of one reuse: while PROVISIONING (the target's identity
    cannot be resolved, or disagrees with the design it is bound to) and while
    reading that binding back BEFORE a dispatch (a provisioned reuse whose
    identity row is missing, whose recorded magic differs from the strategy row,
    or whose symbol/timeframe no longer agree with the link and the design).
    Both are refusals to hand a dispatch a magic this library cannot vouch for,
    and neither substitutes a value from anywhere else -- never a caller's
    argument, never the retained source's compiled default.
    """


class StrategyMagicBindingUnknownDesignError(StrategyMagicBindingRefusedError):
    """The design a target-owned magic was asked about is not registered here.

    A DISTINCT type rather than a message, because two callers must answer it
    differently and neither may guess. The driver's `artifacts.design_id` is
    documented as an informational label -- it exists so a generated report can
    name the design -- so a drive whose label names no row has nothing to bind
    and is simply not a reuse. The MCP research session's design-keyed tools
    have their own, sharper answer for a design that does not exist, and it must
    be the one the caller sees. Every other refusal keeps its own type, so
    "this design is unknown" can never be folded into "this binding disagrees".
    """


class StrategyReuseMagicAuthority:
    """Resolve, and later re-check, ONE reused design's target-owned magic.

    TWO OPERATIONS, ONE CONTRACT, and the order between them is the whole
    design:

    - `provision()` runs at the REUSE boundary (a completed materialization) and
      is the only thing that can ALLOCATE. It resolves the target design's own
      `(strategy_id, version)` row through the existing
      `resolve_strategy_identity()` rule -- the same bounded, collision-retrying
      allocation every drive path already uses, never a second counter -- then
      records the `strategy_library_evaluation_links` row that marks this design
      as a reuse of that version and pins the resolved magic as the value every
      later dispatch of this candidate must carry. NO MAGIC ARGUMENT EXISTS: the
      value is what the repository allocated, and a caller cannot supply, prefer
      or override one.

    - `dispatch_binding()` runs BEFORE every dispatch and is READ-ONLY. A
      design with NO evaluation link was not provisioned as a reuse, so it is
      answered `None` and the ordinary authored path is untouched. A design WITH
      a link must produce a binding that agrees with BOTH the link and the
      design's own immutable declaration on every field: the identity row is
      re-read, the magic recorded in the link must equal the row's own
      `magic_number`, and the declared symbol/timeframe must be the row's and
      the link's. A missing row, a different magic, or a different market is
      REFUSED -- never silently re-resolved, never defaulted, and never allowed
      to reach a tester.

    THE LINK IS THE MARKER, AND IT IS ALSO THE PROVENANCE. Nothing here infers
    "this design is a reuse" from a row that exists for other reasons (a drive
    allocates the same kind of row for an authored design), from source text, or
    from timing. The link names the version, the design, the campaign and the
    effective inputs the reuse was provisioned with, so the flag a dispatch
    consults is the same durable record that later reads back what was reused.

    WHY THE MAGIC IS NOT IN THE VERSION'S SUPPORTED-INPUT CONTRACT. See
    `_INPUT_MAGIC_NAME`: the published contract is immutable and per-version, a
    legacy contract pins no magic entry, and the magic belongs to the TARGET.
    The link's `effective_inputs` therefore DOES carry `InpMagicNumber` -- that
    is what the target's dispatch will configure -- while the comparison against
    the version's contract deliberately does not.

    NO CLOCK IS HELD. `provision()` takes `now_utc` explicitly, mirroring
    `freeze_and_mint()`/`register_native_authorship()`, so the identity row, the
    link row and the materialization that caused them all carry ONE caller-
    supplied instant.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        artifacts: StrategyLibraryArtifactStore | None = None,
        version: int = DEFAULT_STRATEGY_VERSION,
        max_attempts: int = 3,
    ) -> None:
        if isinstance(version, bool) or not isinstance(version, int) or version <= 0:
            raise StrategyLibraryPreviewContractError(
                "version must be a positive strategy version"
            )
        self._conn = conn
        self._version = version
        self._max_attempts = max_attempts
        self._designs = StrategyDesignRepository(conn)
        self._strategies = StrategyRepository(conn)
        self._artifacts = artifacts
        self._repository: StrategyLibrary | None = None

    @property
    def version(self) -> int:
        """The strategy version every binding this authority resolves names."""
        return self._version

    def evaluation_link_id(self, design_id: str) -> str:
        """The preliminary evaluation-link id created before a candidate exists.

        DERIVED rather than minted, and that is what makes both ends of the
        contract deterministic: provisioning is idempotent (a retry re-registers
        the same link id with the same content and converges), and the dispatch
        read needs no lookup table -- it recomputes the id from the design it is
        about to dispatch. `design_id` is globally unique, so two targets can
        never share one link.
        """
        return f"reuse-{_require_identifier(design_id, field_name='design_id')}"

    def candidate_evaluation_link_id(self, design_id: str, candidate_id: str) -> str:
        """The distinct deterministic evaluation link completed by native mint."""
        design = _require_identifier(design_id, field_name="design_id")
        candidate = _require_identifier(candidate_id, field_name="candidate_id")
        return f"reuse-{design}-candidate-{candidate}"

    def provision(
        self,
        *,
        design_id: str,
        version_id: str,
        manifest_sha256: str,
        effective_inputs: Mapping[str, object],
        now_utc: str,
        repository: StrategyLibrary | None = None,
    ) -> StrategyMagicBinding:
        """Bind ONE target design's own native identity, and record the link.

        The reservation order is deliberate and fails closed at every step:
        the target design is re-read, the identity is resolved through
        `resolve_strategy_identity()` (which itself refuses a symbol, timeframe
        or magic that disagrees with an already-registered row), the resolved
        row is required to agree with the design's OWN immutable declaration,
        and only then is the link recorded with the magic the row owns.

        `repository` is the caller's already-constructed library repository when
        it has one (the materialization service does, and it is the one holding
        the artifact store its version was verified against). Built here
        otherwise, from this connection and `DEFAULT_LIBRARY_ARTIFACT_ROOT`.
        """
        design_record = self._require_design(design_id)
        design = self._design_document(design_id, design_record.design_json)
        strategy = resolve_strategy_identity(
            self._conn,
            strategy_id=design.strategy_id,
            version=self._version,
            symbol=design.market.symbol,
            period=design.market.timeframe,
            now_fn=lambda: now_utc,
            max_attempts=self._max_attempts,
        )
        binding = self._binding_from_row(strategy, design=design)
        effective = dict(effective_inputs)
        existing = effective.get(_INPUT_MAGIC_NAME)
        if existing is not None and existing != binding.magic_number:
            raise StrategyMagicBindingRefusedError(
                f"the effective inputs this materialization declares carry "
                f"{_INPUT_MAGIC_NAME}={existing!r} while the target design's own allocated "
                f"identity owns {binding.magic_number!r}; the target-owned magic is "
                "resolved, never supplied"
            )
        effective[_INPUT_MAGIC_NAME] = binding.magic_number
        links = self._link_repository(repository)
        try:
            links.register_evaluation_link(
                evaluation_link_id=self.evaluation_link_id(design_id),
                version_id=version_id,
                effective_inputs=effective,
                created_at_utc=now_utc,
                campaign_id=design_record.campaign_id,
                design_id=design_id,
                symbol=design.market.symbol,
                timeframe=design.market.timeframe,
            )
        except (StrategyLibraryConflictError, StrategyLibraryContractError) as exc:
            raise StrategyMagicBindingRefusedError(
                f"the reuse link for target design {design_id!r} could not be recorded "
                f"({type(exc).__name__}); a design holds at most one reuse of one version, and "
                "an existing link that disagrees is never overwritten"
            ) from exc
        return binding

    def dispatch_binding(
        self, *, design_id: str, campaign_row_id: int
    ) -> StrategyMagicBinding | None:
        """The target-owned identity a dispatch of `design_id` must run under.

        `None` means "this design is not a reused library version", which is
        every ordinary authored design: no link was recorded for it, so nothing
        here has a magic to hand out and the authored path stays exactly as it
        was. Every other outcome either returns the verified binding or refuses.

        `campaign_row_id` is the campaign the DISPATCH belongs to, and it is
        checked rather than assumed: a reuse link names the campaign its design
        belongs to, so a candidate driven in a campaign that is not that one
        cannot borrow the binding.

        THE DESIGN IS READ FIRST, so an unknown design can never be answered
        `None`. It raises `StrategyMagicBindingUnknownDesignError` -- a TYPE of
        its own, so the two callers that must answer it differently can: the
        driver treats an informational `artifacts.design_id` that names no row as
        "not a reuse", and the MCP design-keyed tools let their own
        `DesignNotFoundError` speak instead of replacing it with this library's
        vocabulary. Every OTHER refusal is a disagreement about a design this
        database holds, and none of them may be read as "carry on without a
        magic".
        """
        design_record = self._require_design(design_id)
        links = self._link_repository(None)
        try:
            links.require_no_unresolved_reuse_marker(design_id)
        except (StrategyLibraryConflictError, StrategyLibraryIntegrityError) as exc:
            raise StrategyMagicBindingRefusedError(str(exc)) from exc
        try:
            link = links.get_evaluation_link(
                self.evaluation_link_id(design_id)
            )
        except (StrategyLibraryIntegrityError, StrategyLibraryContractError) as exc:
            raise StrategyMagicBindingRefusedError(
                f"the reuse link for target design {design_id!r} no longer agrees with its "
                f"own recorded digests ({type(exc).__name__}), so the magic it pins cannot be "
                "read"
            ) from exc
        if link is None:
            if design_record.candidate_id is not None:
                row = self._conn.execute(
                    "SELECT candidate_id FROM candidates WHERE id = ?",
                    (design_record.candidate_id,),
                ).fetchone()
                if row is not None and self._link_repository(None).get_evaluation_link(
                    self.candidate_evaluation_link_id(design_id, row[0])
                ) is not None:
                    raise StrategyMagicBindingRefusedError(
                        f"target design {design_id!r} has a candidate-bound reuse link but its "
                        "preliminary reuse link is missing; refusing to treat this reuse as "
                        "ordinary authored work"
                    )
            return None
        if link.design_id != design_id:
            raise StrategyMagicBindingRefusedError(
                f"the reuse link {link.evaluation_link_id!r} does not name target design "
                f"{design_id!r}, so it cannot authorize a dispatch of it"
            )
        if link.campaign_id is None or link.campaign_id != design_record.campaign_id:
            raise StrategyMagicBindingRefusedError(
                f"the reuse link for target design {design_id!r} names campaign row "
                f"{link.campaign_id!r}, not the campaign its design belongs to; refusing to "
                "dispatch under an identity recorded against another campaign"
            )
        if campaign_row_id != design_record.campaign_id:
            raise StrategyMagicBindingRefusedError(
                f"target design {design_id!r} belongs to campaign row "
                f"{design_record.campaign_id!r}, not to the campaign this dispatch belongs "
                f"to ({campaign_row_id!r}); a reused candidate is dispatched only inside its "
                "own campaign"
            )
        design = self._design_document(design_id, design_record.design_json)
        recorded_magic = self._recorded_magic(link.effective_inputs_json, design_id=design_id)
        # THE MISSING-BINDING CASE, and the reason it is a refusal rather than a
        # fallback: this design is a PROVISIONED REUSE, so a dispatch of it must
        # run under its own identity -- and there is no other magic this library
        # could substitute for one that is not there (the caller's word, the
        # source's compiled default and a fresh allocation are all excluded by
        # contract).
        try:
            strategy = self._strategies.get(design.strategy_id, self._version)
        except KeyError as exc:
            raise StrategyMagicBindingRefusedError(
                f"target design {design_id!r} is linked to a reuse of a library version, and "
                f"no strategies row exists for ({design.strategy_id!r}, version "
                f"{self._version!r}); a provisioned reuse has no compiled default to fall back "
                "on, so this dispatch is refused before any tester is reached"
            ) from exc
        binding = self._binding_from_row(strategy, design=design)
        if binding.magic_number != recorded_magic:
            raise StrategyMagicBindingRefusedError(
                f"target design {design_id!r} is linked to magic {recorded_magic!r}, while the "
                f"strategy row it resolves to owns {binding.magic_number!r}; the provisioned "
                "identity is the only one this dispatch may use, and a disagreement is refused "
                "rather than re-resolved"
            )
        if (link.symbol, link.timeframe) != (binding.symbol, binding.timeframe):
            raise StrategyMagicBindingRefusedError(
                f"the reuse link for target design {design_id!r} was recorded for "
                f"{link.symbol!r}/{link.timeframe!r}, while the identity it resolves to is "
                f"{binding.symbol!r}/{binding.timeframe!r}; refusing to dispatch a "
                "market this reuse was not recorded against"
            )
        return binding

    def require_candidate_link(
        self, *, design_id: str, candidate_id: str, campaign_row_id: int
    ) -> None:
        """Require the exact append-only candidate link before a native drive.

        Authoring smoke/semantic checks happen BEFORE mint and continue to use
        the preliminary link. The orchestrator calls this separate guard only
        for a minted drive, where candidate identity exists and the completed
        link is mandatory.
        """
        design_record = self._require_design(design_id)
        try:
            preliminary = self._link_repository(None).get_evaluation_link(
                self.evaluation_link_id(design_id)
            )
        except (StrategyLibraryIntegrityError, StrategyLibraryContractError) as exc:
            raise StrategyMagicBindingRefusedError(
                f"the preliminary reuse link for target design {design_id!r} failed its "
                f"stored digest validation ({type(exc).__name__})"
            ) from exc
        if preliminary is None or preliminary.candidate_id is not None:
            raise StrategyMagicBindingRefusedError(
                f"target design {design_id!r} has no valid candidate-less preliminary reuse link"
            )
        if design_record.candidate_id is None or design_record.campaign_id != campaign_row_id:
            raise StrategyMagicBindingRefusedError(
                f"target design {design_id!r} is not minted into the campaign for this dispatch"
            )
        candidate_row = self._conn.execute(
            "SELECT candidate_id, campaign_id FROM candidates WHERE id = ?",
            (design_record.candidate_id,),
        ).fetchone()
        if (
            candidate_row is None
            or candidate_row[0] != candidate_id
            or candidate_row[1] != campaign_row_id
        ):
            raise StrategyMagicBindingRefusedError(
                f"target design {design_id!r} does not mint the candidate named by this dispatch"
            )
        try:
            completed = self._link_repository(None).get_evaluation_link(
                self.candidate_evaluation_link_id(design_id, candidate_id)
            )
        except (StrategyLibraryIntegrityError, StrategyLibraryContractError) as exc:
            raise StrategyMagicBindingRefusedError(
                f"candidate-bound reuse link for target design {design_id!r} failed its "
                f"stored digest validation ({type(exc).__name__})"
            ) from exc
        if (
            completed is None
            or completed.design_id != design_id
            or completed.campaign_id != campaign_row_id
            or completed.candidate_id != design_record.candidate_id
            or completed.version_id != preliminary.version_id
            or completed.manifest_sha256 != preliminary.manifest_sha256
            or completed.effective_inputs_sha256 != preliminary.effective_inputs_sha256
            or completed.symbol != preliminary.symbol
            or completed.timeframe != preliminary.timeframe
            or completed.native_result_reference != preliminary.native_result_reference
        ):
            raise StrategyMagicBindingRefusedError(
                f"target design {design_id!r} has no matching immutable candidate-bound reuse "
                "link; refusing dispatch before any tester is reached"
            )

    def dispatch_effective_inputs(
        self, *, design_id: str, campaign_row_id: int, candidate_id: str
    ) -> dict[str, object] | None:
        """Read the authenticated, full target input map for a native dispatch.

        Both immutable links are re-read through the library repository, whose
        digest checks authenticate their stored documents. The candidate link
        must be the exact completion of the preliminary link; callers never
        supply or reconstruct effective inputs from candidate JSON.
        """
        binding = self.dispatch_binding(
            design_id=design_id, campaign_row_id=campaign_row_id
        )
        if binding is None:
            return None
        self.require_candidate_link(
            design_id=design_id,
            candidate_id=candidate_id,
            campaign_row_id=campaign_row_id,
        )
        links = self._link_repository(None)
        preliminary = links.get_evaluation_link(self.evaluation_link_id(design_id))
        completed = links.get_evaluation_link(
            self.candidate_evaluation_link_id(design_id, candidate_id)
        )
        if preliminary is None or completed is None:
            raise StrategyMagicBindingRefusedError(
                f"target design {design_id!r} is missing an authenticated reuse link"
            )
        try:
            preliminary_inputs = json.loads(preliminary.effective_inputs_json)
            completed_inputs = json.loads(completed.effective_inputs_json)
        except (TypeError, ValueError) as exc:
            raise StrategyMagicBindingRefusedError(
                f"reuse links for target design {design_id!r} contain malformed effective inputs"
            ) from exc
        if (
            not isinstance(preliminary_inputs, dict)
            or not isinstance(completed_inputs, dict)
            or preliminary_inputs != completed_inputs
        ):
            raise StrategyMagicBindingRefusedError(
                f"preliminary and candidate-bound reuse inputs for target design {design_id!r} "
                "do not agree"
            )
        recorded_magic = self._recorded_magic(
            completed.effective_inputs_json, design_id=design_id
        )
        if recorded_magic != binding.magic_number:
            raise StrategyMagicBindingRefusedError(
                f"authenticated reuse inputs for target design {design_id!r} disagree with "
                "its native identity"
            )
        return dict(completed_inputs)

    def project_selected_parameters(
        self,
        *,
        candidate_id: int,
        campaign_row_id: int,
        selected_parameters: Mapping[str, object],
    ) -> dict[str, object]:
        """Project a full decisive map to design parameters, refusing drift.

        The immutable linked inputs define the allowed key set and every
        kernel-owned value. Only declared design parameters may vary across a
        selected optimization point; all other fields must still equal the
        authenticated link exactly. Ordinary, unlinked candidates are unchanged.
        """
        record = self._designs.get_by_candidate(candidate_id)
        if record is None:
            return dict(selected_parameters)
        effective = self.dispatch_effective_inputs(
            design_id=record.design_id,
            campaign_row_id=campaign_row_id,
            candidate_id=self._candidate_key(candidate_id),
        )
        if effective is None:
            return dict(selected_parameters)
        design = self._design_document(record.design_id, record.design_json)
        declared = {parameter.name for parameter in design.parameters}
        selected = dict(selected_parameters)
        for name, value in effective.items():
            if name not in declared and name in selected and selected[name] != value:
                raise StrategyMagicBindingRefusedError(
                    f"decisive parameters for linked candidate {candidate_id!r} disagree with "
                    f"authenticated native magic/kernel input {name!r}"
                )
        if set(selected) != set(effective):
            raise StrategyMagicBindingRefusedError(
                f"decisive parameters for linked candidate {candidate_id!r} do not have the "
                "exact authenticated effective-input key set"
            )
        if not declared.issubset(selected):
            raise StrategyMagicBindingRefusedError(
                f"decisive parameters for linked candidate {candidate_id!r} omit a declared "
                "design parameter"
            )
        return {name: selected[name] for name in declared}

    def _candidate_key(self, candidate_row_id: int) -> str:
        row = self._conn.execute(
            "SELECT candidate_id FROM candidates WHERE id=?", (candidate_row_id,)
        ).fetchone()
        if row is None:
            raise StrategyMagicBindingRefusedError(
                f"candidate row {candidate_row_id!r} is unavailable for linked parameter projection"
            )
        return str(row[0])

    def __call__(self, design_id: str) -> int | None:
        """`dispatch_binding()`'s magic, for the injected pre-dispatch seam.

        `None` -- not an error -- is the answer for a design that is not a
        reuse. The `campaign_row_id` this needs is resolved from the design row
        itself, which the read below re-reads anyway; a caller that must also
        check the ACTIVE campaign binding (the MCP research session, the
        driver) calls `dispatch_binding()` directly.
        """
        design_record = self._require_design(design_id)
        binding = self.dispatch_binding(
            design_id=design_id, campaign_row_id=design_record.campaign_id
        )
        return None if binding is None else binding.magic_number

    # -- reads and refusals -----------------------------------------------

    def _require_design(self, design_id: str):
        """The target's own `strategy_designs` row, or a refusal."""
        identifier = _require_identifier(design_id, field_name="design_id")
        record = self._designs.get(identifier)
        if record is None:
            raise StrategyMagicBindingUnknownDesignError(
                f"target design {identifier!r} is not registered in this database, so it has "
                "no native strategy identity a reuse could bind"
            )
        return record

    def _design_document(self, design_id: str, design_json: str) -> StrategyDesign:
        """The target's immutable declaration, or a refusal."""
        try:
            return StrategyDesign.model_validate_json(design_json)
        except (ValueError, TypeError) as exc:
            raise StrategyMagicBindingRefusedError(
                f"target design {design_id!r} is not constructible "
                f"({type(exc).__name__}), so its own declared symbol, timeframe and strategy "
                "id cannot be compared with the identity a reuse would bind"
            ) from exc

    def _binding_from_row(
        self, strategy: Strategy, *, design: StrategyDesign
    ) -> StrategyMagicBinding:
        """The row's identity, required to agree with the design's declaration.

        `resolve_strategy_identity()` already refuses a row whose symbol,
        timeframe or operator-supplied magic disagrees with what THIS call
        resolved, so the checks below are the ones that call cannot make: the
        row's `strategy_id` is the design's own immutable slug, and the row's
        version is this authority's version. They are re-stated rather than
        trusted because the row can also have been created by a DIFFERENT
        caller with a different intent.
        """
        if strategy.strategy_id != design.strategy_id:
            raise StrategyMagicBindingRefusedError(
                f"the resolved strategy row names {strategy.strategy_id!r}, not target design "
                f"{design.strategy_id!r}"
            )
        if strategy.version != self._version:
            raise StrategyMagicBindingRefusedError(
                f"the resolved strategy row is version {strategy.version!r}, not the "
                f"version {self._version!r} this reuse binds; a drive at another version is "
                "refused rather than repointed"
            )
        if strategy.symbol != design.market.symbol or strategy.timeframe != design.market.timeframe:
            raise StrategyMagicBindingRefusedError(
                f"the resolved strategy row is {strategy.symbol!r}/{strategy.timeframe!r}, "
                f"while target design {design.strategy_id!r} declares "
                f"{design.market.symbol!r}/{design.market.timeframe!r}; a reuse binds the "
                "market its own design declares"
            )
        return StrategyMagicBinding(
            strategy_id=strategy.strategy_id,
            version=strategy.version,
            magic_number=_require_positive_magic(
                strategy.magic_number, field="strategies.magic_number"
            ),
            symbol=strategy.symbol,
            timeframe=strategy.timeframe,
        )

    def _recorded_magic(self, effective_inputs_json: str, *, design_id: str) -> int:
        """The magic the reuse link recorded, or a refusal.

        A link that carries no usable magic is the "missing binding" case:
        the design is marked as a reuse, so a dispatch MUST NOT fall back to the
        retained source's compiled default, and there is nothing else to use.
        """
        try:
            document = json.loads(effective_inputs_json)
        except (TypeError, ValueError) as exc:
            raise StrategyMagicBindingRefusedError(
                f"the reuse link for target design {design_id!r} carries effective inputs that "
                "cannot be read, so the target-owned magic it pins is unavailable"
            ) from exc
        if not isinstance(document, Mapping):
            raise StrategyMagicBindingRefusedError(
                f"the reuse link for target design {design_id!r} does not carry an effective "
                "input map, so the target-owned magic it pins is unavailable"
            )
        if _INPUT_MAGIC_NAME not in document:
            raise StrategyMagicBindingRefusedError(
                f"the reuse link for target design {design_id!r} records no "
                f"{_INPUT_MAGIC_NAME}; this design is a provisioned reuse, so a dispatch "
                "cannot proceed on the retained source's own compiled default, and there is "
                "no other magic to fall back to"
            )
        return _require_positive_magic(
            document[_INPUT_MAGIC_NAME],
            field=f"the reuse link's {_INPUT_MAGIC_NAME}",
        )

    def _link_repository(self, repository: StrategyLibrary | None) -> object:
        """The library repository links are registered and read through.

        ONE repository type, never a second SQL surface: the caller's own when
        it has one (the materialization service holds the store its version was
        verified against), otherwise the repository of a library built from
        this connection and `DEFAULT_LIBRARY_ARTIFACT_ROOT`. Both expose the
        same `register_evaluation_link()` / `get_evaluation_link()` pair, so the
        projection, the digest checks and the write-once triggers behind a link
        are the same on either path.

        THE ROOT IS NEVER DEREFERENCED HERE, and that is why constructing the
        store for a LINK-Only reader is sound rather than a convenience: a link
        is a database row, `get_evaluation_link()` is pure SQL, and no blob path
        is built or opened by this authority. A store-free reader for that table
        belongs in `rtb.storage.strategy_library`, which is the one SQL surface
        for it and lies outside this change; until then the sanctioned
        repository is constructed with the store it requires. See
        `DEFAULT_LIBRARY_ARTIFACT_ROOT`.
        """
        if repository is not None:
            return repository.repository
        if self._repository is None:
            store = self._artifacts
            if store is None:
                store = StrategyLibraryArtifactStore(DEFAULT_LIBRARY_ARTIFACT_ROOT)
            self._repository = StrategyLibrary(self._conn, artifacts=store)
        return self._repository.repository


class _SourcePinnedPreviewService(StrategyLibraryPreviewService):
    """The preview, judging ONE already-resolved source instead of resolving again.

    The materialization resolves its source once; the executable verdict, the
    version re-check, the original design and the catalog install all read that
    same immutable view, so no decision is taken on a hybrid of two resolutions.
    """

    def __init__(self, conn: sqlite3.Connection, *, source: ResolvedVersionSource,
                 **roots: object) -> None:
        super().__init__(conn, **roots)  # type: ignore[arg-type]
        self._pinned = source

    def resolve_source(
        self, version_id: str, *, library_strategy_id: str | None = None
    ) -> ResolvedVersionSource:
        pinned = self._pinned
        if version_id != pinned.version.version_id or (
            library_strategy_id is not None
            and library_strategy_id != pinned.version.library_strategy_id
        ):
            return super().resolve_source(version_id, library_strategy_id=library_strategy_id)
        return pinned


class StrategyLibraryMaterializationService:
    """Materialize ONE published version's retained source into a DRAFTED design.

    Constructed from the SAME application-selected roots publication used
    (managed artifact root, generation workspace root, audited kernel root), so
    the bytes that are verified are the bytes publication stored, written where
    the native authoring tools write. No clock is held and no state is cached:
    every call re-reads the version, re-measures the preview and re-hashes the
    blob.

    `durable_authority` (T4b2b) is the session's program-owned durable version
    authority. With it, a version this database never authored is materialized
    from its verified durable source, and its program-owned catalog identity
    (the strategy and version rows, never foreign RUN history) is installed
    together with the pending-reuse marker. Without it (`None`) only versions
    this database already holds can be materialized, exactly as before.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        artifact_root: str | Path,
        workspace_root: str | Path,
        kernel_root: str | Path,
        durable_authority=None,
    ) -> None:
        self._conn = conn
        self._artifact_root = Path(artifact_root)
        self._workspace_root = Path(workspace_root)
        self._kernel_root = Path(kernel_root)
        self._durable = durable_authority
        self._artifacts = StrategyLibraryArtifactStore(self._artifact_root)
        self._repository = StrategyLibrary(self._conn, artifacts=self._artifacts).repository
        self._preview = StrategyLibraryPreviewService(
            conn, artifact_root=self._artifact_root, kernel_root=self._kernel_root,
            durable_authority=durable_authority,
        )

    # -- read-only accessors ----------------------------------------------

    @property
    def artifact_root(self) -> Path:
        """The managed artifact root the retained source is verified under."""
        return self._artifact_root

    @property
    def workspace_root(self) -> Path:
        """The generation workspace root the target design is resolved under."""
        return self._workspace_root

    @property
    def kernel_root(self) -> Path:
        """The audited kernel root the freshness preview re-checks."""
        return self._kernel_root

    # -- the operation ----------------------------------------------------

    def materialize(
        self,
        request: StrategyMaterializationRequest,
        *,
        campaign_row_id: int,
        now_utc: str,
    ) -> StrategyMaterializationResult:
        """Write `request`'s version source into its target design, or refuse.

        `campaign_row_id` is the BOUND campaign's own row id, supplied by the
        caller that holds the binding (the research MCP session). It is checked
        rather than trusted: the named public campaign must resolve to exactly
        that row, and the target design must belong to it. Both checks run
        before the preview, and the preview runs before any write.

        `now_utc` is the ONE instant this call stamps, taken explicitly for the
        same reason `freeze_and_mint()` takes one: this service holds no clock,
        and the identity row, the reuse link and the report all carry the same
        caller-supplied moment.

        The order below is the order the refusals are REPORTED in, and it is
        deliberate: the target's own authority first, then the fresh executable
        verdict, then the version re-read, then the declaration agreement (which
        needs the version's own immutable design), then the direction-set
        agreement and the intent agreement, then the effective inputs, and only
        then the read-back that decides between a verified no-op and the one
        write.

        EVERY refusal below is raised BEFORE the exclusive create is reached,
        except the create's own confinement failure -- which writes nothing by
        construction -- and the create's own occupancy conflict, which writes
        nothing either and reports the design, the filename and the version.
        """
        if not isinstance(request, StrategyMaterializationRequest):
            raise StrategyLibraryPreviewContractError(
                "the materialization requires a StrategyMaterializationRequest value"
            )
        if (
            isinstance(campaign_row_id, bool)
            or not isinstance(campaign_row_id, int)
            or campaign_row_id <= 0
        ):
            raise StrategyLibraryPreviewContractError(
                "campaign_row_id must be the positive row id of the campaign this "
                "materialization is authorized for"
            )
        self._require_bound_campaign(request, campaign_row_id=campaign_row_id)
        design = self._target_design(request, campaign_row_id=campaign_row_id)
        # FRESH, at the moment of use, from the COMPLETE declaration. A preview
        # taken earlier -- by a tool call, by the operator API, by an LLM -- is
        # not an authority to write: this is the verdict that gates the write.
        # The source is resolved ONCE (local history, or the durable default
        # load) and the verdict judges exactly that source.
        source = self._preview.resolve_source(
            request.reuse.version_id, library_strategy_id=request.reuse.library_strategy_id
        )
        preview = _SourcePinnedPreviewService(
            self._conn, source=source, artifact_root=self._artifact_root,
            kernel_root=self._kernel_root, durable_authority=self._durable,
        ).preview_reuse(request.reuse)
        if not preview.executable:
            raise StrategyLibraryMaterializationRefusedError(
                "refusing to materialize: this version is not executable for the declared "
                "evaluation -- " + "; ".join(preview.blockers)
            )
        content, source_bytes, record = self._recheck_source(request, preview, source)
        self._require_target_matches_declaration(request, design)
        original = self._original_design(source)
        self._require_direction_equivalence(request, design, original)
        self._require_intent_equivalence(request, design, original)
        self._require_effective_inputs_supported(request, design, record, original)
        self._require_source_numeric_bounds(request, design, original)
        relpath = self._relpath_for(design)
        existing = self._existing_source_bytes(design_id=request.design_id, relpath=relpath)
        if existing is not None and existing != source_bytes:
            raise self._existing_source_refusal(request, relpath=relpath, record=record)
        # This append-only commit point precedes every source write. If the
        # process stops after it, all ordinary authoring/verification/dispatch
        # paths see an unresolved marker and refuse; only this exact-version
        # exclusive writer can resume it. A DURABLE source first installs its
        # program-owned catalog identity, in the same transaction as the marker.
        if source.origin == "durable":
            self._install_durable_identity(request, source, now_utc=now_utc)
        else:
            self._register_marker(request, record, now_utc=now_utc)
        if existing is None:
            # THE CREATE IS THE GUARD, NOT THIS READ. The read above asked
            # "what is there now"; `write_project_file_exclusive` asks the OS to
            # create the file or fail, and a file some other writer placed in the
            # interval is refused rather than replaced. See `_write()`.
            self._write(
                request,
                relpath=relpath,
                content=content,
                source_bytes=source_bytes,
                record=record,
            )
        # POST-READ AND RE-HASH, on BOTH paths: the operation is reported only
        # once the bytes at the derived destination are the version's own.
        self._require_destination_bytes(
            request, relpath=relpath, source_bytes=source_bytes, record=record
        )
        # THE TARGET-OWNED NATIVE IDENTITY, PROVISIONED HERE AND NOT AT
        # `freeze_and_mint`: the authoring verification stages run before any
        # drive, and native identity is otherwise allocated at drive start, so a
        # reuse that waited would spend `run_smoke`/`run_semantic` under the
        # retained source's own compiled default. This runs LAST, after the
        # bytes are verified, because it is a statement about a design that now
        # genuinely holds this version's source: a refused materialization
        # allocates no identity and records no link. It is idempotent -- a retry
        # resolves the SAME strategy row (the allocation rule returns an
        # existing row verbatim) and re-registers the same link -- so the
        # verified no-op above stays a no-op end to end.
        authority = self._magic_authority()
        binding = authority.provision(
            design_id=request.design_id,
            version_id=record.version_id,
            manifest_sha256=record.manifest_sha256,
            effective_inputs=_effective_inputs(
                design, dict(request.reuse.requested_inputs or {})
            ),
            now_utc=now_utc,
            repository=StrategyLibrary(self._conn, artifacts=self._artifacts),
        )
        # Reported from the RE-READ row, so the identifiers and digests in the
        # reply are the ones the written bytes were verified against rather than
        # a projection of the preview that gated them. `bytes_written` is the size
        # of that VERIFIED source, not the number of bytes this call created: on
        # a verified no-op nothing was created and the same result document is
        # reported, which is what makes a retry idempotent.
        return StrategyMaterializationResult(
            campaign_id=request.campaign_id,
            design_id=request.design_id,
            library_strategy_id=record.library_strategy_id,
            version_id=record.version_id,
            relpath=relpath,
            bytes_written=len(source_bytes),
            source_sha256=record.source_sha256,
            manifest_sha256=record.manifest_sha256,
            provenance_sha256=record.provenance_sha256,
            target_strategy_id=binding.strategy_id,
            target_strategy_version=binding.version,
            target_magic_number=binding.magic_number,
            evaluation_link_id=authority.evaluation_link_id(request.design_id),
        )

    # -- the write-ahead commit point --------------------------------------

    def _register_marker(
        self,
        request: StrategyMaterializationRequest,
        record: LibraryVersionRecord,
        *,
        now_utc: str,
    ) -> None:
        """Commit the pending-reuse marker (joins an open caller transaction)."""
        try:
            self._repository.register_pending_reuse_marker(
                design_id=request.design_id,
                version_id=record.version_id,
                manifest_sha256=record.manifest_sha256,
                source_sha256=record.source_sha256,
                created_at_utc=now_utc,
            )
        except (StrategyLibraryConflictError, StrategyLibraryContractError) as exc:
            raise StrategyLibraryMaterializationRefusedError(
                f"the durable pending reuse marker could not be committed "
                f"({type(exc).__name__}); no target source was written"
            ) from exc

    def _install_durable_identity(
        self,
        request: StrategyMaterializationRequest,
        source: ResolvedVersionSource,
        *,
        now_utc: str,
    ) -> None:
        """Install the version's catalog identity and the marker in ONE transaction.

        Only the program-owned strategy and version rows are installed, with
        every non-integer-key column exactly as the durable identity records it
        (name, descriptions, request identity, digests, manifest, timestamps);
        each row is read back and compared column by column, and any difference
        refuses. Nothing of the origin RUN -- designs, campaigns, evidence,
        attestations, results, links -- is copied, and the installed row is not
        target validation.

        The shared transaction helper JOINS an open caller transaction without a
        savepoint, so a refusal there could leave half an install for the caller
        to commit. This path therefore requires to OWN its transaction and is
        refused before any mutation when the caller has one open. Immediately
        before the install the source is resolved again and must equal the one
        the verdict judged: a version whose durable proof changed meanwhile is
        refused, never installed from a stale reading.
        """
        if self._conn.in_transaction:
            raise StrategyLibraryMaterializationRefusedError(
                "a durable library version is materialized only in a transaction this call "
                "owns, and the caller holds one open; nothing was installed or written"
            )
        current = self._preview.resolve_source(
            request.reuse.version_id, library_strategy_id=request.reuse.library_strategy_id
        )
        if current != source:
            raise StrategyLibraryMaterializationRefusedError(
                f"version {source.version.version_id}'s durable source changed after it was "
                "measured; refusing before installing or writing anything"
            )
        strategy, version = source.strategy, source.version
        if strategy is None:
            raise StrategyLibraryMaterializationRefusedError(
                f"version {version.version_id}'s durable source carries no strategy identity; "
                "nothing was installed or written"
            )
        try:
            with transaction(self._conn):
                self._repository.register_strategy(
                    library_strategy_id=strategy.library_strategy_id,
                    name=strategy.name,
                    description=strategy.description,
                    created_at_utc=strategy.created_at_utc,
                )
                self._repository.register_version(
                    manifest=version.manifest,
                    registration_request_id=version.registration_request_id,
                    created_at_utc=version.created_at_utc,
                )
                installed = (
                    self._repository.get_strategy(strategy.library_strategy_id),
                    self._repository.get_version(version.version_id),
                )
                if (
                    None in installed
                    or _catalog_columns(installed[0]) != _catalog_columns(strategy)
                    or _catalog_columns(installed[1]) != _catalog_columns(version)
                ):
                    raise StrategyLibraryConflictError(
                        "the installed catalog identity differs from the durable identity"
                    )
                self._repository.register_pending_reuse_marker(
                    design_id=request.design_id,
                    version_id=version.version_id,
                    manifest_sha256=version.manifest_sha256,
                    source_sha256=version.source_sha256,
                    created_at_utc=now_utc,
                )
        except (
            StrategyLibraryConflictError,
            StrategyLibraryContractError,
            StrategyLibraryIntegrityError,
        ) as exc:
            raise StrategyLibraryMaterializationRefusedError(
                f"the catalog identity of version {version.version_id} and its pending reuse "
                f"marker could not be committed ({type(exc).__name__}); nothing was installed "
                "and no target source was written"
            ) from exc
        except (StrategyLibraryArtifactMissingError, StrategyLibraryArtifactIntegrityError) as exc:
            raise self._filesystem_refusal(exc) from exc

    # -- target authority -------------------------------------------------

    def _require_bound_campaign(
        self, request: StrategyMaterializationRequest, *, campaign_row_id: int
    ) -> None:
        """The named public campaign must BE the campaign this caller owns."""
        try:
            campaign = CampaignRepository(self._conn).get(request.campaign_id)
        except KeyError as exc:
            raise StrategyLibraryMaterializationRefusedError(
                f"campaign {request.campaign_id!r} is not registered in this database, so no "
                "materialization can be authorized against it"
            ) from exc
        if campaign.id != campaign_row_id:
            raise StrategyLibraryMaterializationRefusedError(
                f"campaign {request.campaign_id!r} is not the campaign this session is bound "
                "to; a library version is materialized only inside the bound campaign"
            )

    def _target_design(
        self, request: StrategyMaterializationRequest, *, campaign_row_id: int
    ) -> StrategyDesign:
        """The DRAFTED design of the BOUND campaign that receives the source.

        A target that does not exist, belongs elsewhere, or is no longer
        DRAFTED is refused HERE rather than by the write: both writers refuse a
        non-DRAFTED row too, but they refuse it AFTER resolving a workspace, and
        the caller's real problem is the target they named.
        """
        record = StrategyDesignRepository(self._conn).get(request.design_id)
        if record is None:
            raise StrategyLibraryMaterializationRefusedError(
                f"target design {request.design_id!r} is not registered in this database; a "
                "library version is materialized into an EXISTING design and never into a "
                "design this database does not hold"
            )
        if record.campaign_id != campaign_row_id:
            raise StrategyLibraryMaterializationRefusedError(
                f"target design {request.design_id!r} belongs to campaign row "
                f"{record.campaign_id!r}, not to the campaign this session is bound to"
            )
        if record.status != "DRAFTED":
            raise StrategyLibraryMaterializationRefusedError(
                f"target design {request.design_id!r} is {record.status!r}, not DRAFTED; "
                "materialization writes authored source, and only a DRAFTED design may "
                "receive it"
            )
        try:
            return StrategyDesign.model_validate_json(record.design_json)
        except (ValueError, TypeError) as exc:
            raise StrategyLibraryMaterializationRefusedError(
                f"target design {request.design_id!r} is not constructible "
                f"({type(exc).__name__}), so its declaration cannot be compared with the "
                "requested evaluation"
            ) from exc

    def _original_design(self, source: ResolvedVersionSource) -> StrategyDesign:
        """The IMMUTABLE design this version was published from, or a refusal.

        Resolved from the version's OWN evidence rows through the preview
        module's `_version_bound_direction_record()`, which is the single
        implementation of "which design does this version's provenance chain
        bind" -- and which reports a problem rather than choosing a row when the
        rows disagree.

        FAIL CLOSED, deliberately, and this is the whole reason the helper
        exists: without the original design there is nothing to compare the
        target against, and answering "no comparison available" with "allow"
        would turn the intent rule into decoration exactly where the records are
        weakest. A version that records no provenance digest, no binding
        evidence, an unreadable context, disagreeing rows, or a design this
        database no longer holds is REFUSED.

        Read from the ONE resolved source (T4b2b): the local records, or the
        verified durable identity's design for a version this database never
        authored -- never the target's own (empty) evidence.
        """
        design_id, problem = source.original_design_id, source.design_binding_problem
        if problem is not None or design_id is None:
            raise StrategyLibraryMaterializationRefusedError(
                "refusing to materialize: the design this version was published from cannot be "
                "established from its own immutable records ("
                + (problem or "no design is bound to this version's provenance chain")
                + "), so the target design's logic cannot be compared with the logic the "
                "version actually implements"
            )
        if source.original_design_json is None:
            raise StrategyLibraryMaterializationRefusedError(
                f"refusing to materialize: the design this version was published from "
                f"({design_id!r}) is no longer registered in this database, so its immutable "
                "intent cannot be read and the target design cannot be compared against it"
            )
        try:
            return StrategyDesign.model_validate_json(source.original_design_json)
        except (ValueError, TypeError) as exc:
            raise StrategyLibraryMaterializationRefusedError(
                f"refusing to materialize: the design this version was published from "
                f"({design_id!r}) is not constructible ({type(exc).__name__}), so its "
                "immutable intent cannot be compared with the target design"
            ) from exc

    def _require_target_matches_declaration(
        self, request: StrategyMaterializationRequest, design: StrategyDesign
    ) -> None:
        """The target design's OWN declaration must agree with the evaluation.

        THE SYMBOL AND THE TIMEFRAME ARE COMPARED EXACTLY, never normalised: an
        operator writes the instrument the same way in the design and in the
        request, and folding case here would silently accept `eurusd` for a
        design that declares `EURUSD` -- in a repository whose identifiers are
        ASCII-exact for exactly that reason.

        ABSENT IS NOT COMPATIBLE. A design that declares no direction leaves the
        requested one `unknown` for the TARGET, which is a refusal: the
        declaration is what the author confirmed at the preparation boundary
        (`docs/AUTHOR_INTENT_CONFIRMATION.md`), and this service will not invent
        the half nobody wrote down.

        WHAT THIS RULE SETTLES IS MEMBERSHIP, AND ONLY FOR THE REQUESTED
        DIRECTION. The target's whole declared SET is compared with the set the
        version's own immutable design declares by
        `_require_direction_equivalence()`, which runs once that design has been
        resolved; a target that declares the requested direction AND others is
        refused there, not here.

        THE REQUESTED INPUTS are checked against the TARGET's own frozen input
        contract -- the same `_frozen_input_contract()` publication binds a
        published contract to -- so each effective value is legal for the design
        that will actually run it. An OPTIONAL input the version offers and the
        target design does not declare is NOT compared here: the preview has
        already held the request against the version's published contract, the
        contract's own REQUIRED entries must appear in the request, and a
        parameter the target does not declare cannot be claimed as an evaluation
        this materialization performed. What the design configures WITHOUT being
        asked is the separate rule in `_require_effective_inputs_supported()`.
        """
        reuse = request.reuse
        market = design.market
        if market.symbol != reuse.symbol:
            raise StrategyLibraryMaterializationRefusedError(
                f"target design {request.design_id!r} declares symbol {market.symbol!r}, not "
                f"the requested {reuse.symbol!r}; a version materialized into another "
                "market's design would run an evaluation that design does not describe"
            )
        if market.timeframe != reuse.timeframe:
            raise StrategyLibraryMaterializationRefusedError(
                f"target design {request.design_id!r} declares timeframe "
                f"{market.timeframe!r}, not the requested {reuse.timeframe!r}"
            )
        labels = declared_direction_labels(design.declared_directions)
        if labels is None:
            raise StrategyLibraryMaterializationRefusedError(
                f"target design {request.design_id!r} declares no direction, so the requested "
                f"{reuse.direction!r} is unverified for this target and never compatible; a "
                "direction is DECLARED by the author and is never inferred here"
            )
        if reuse.direction not in labels:
            raise StrategyLibraryMaterializationRefusedError(
                f"target design {request.design_id!r} declares "
                f"{', '.join(labels)}, not the requested {reuse.direction!r}"
            )
        frozen = _frozen_input_contract(design)
        requested = dict(reuse.requested_inputs or {})
        undeclared = sorted(name for name in requested if name not in frozen)
        if undeclared:
            raise StrategyLibraryMaterializationRefusedError(
                f"requested inputs {', '.join(undeclared)} are not declared by target design "
                f"{request.design_id!r}; a materialized evaluation may configure only what "
                "its own design defines"
            )
        for name in sorted(requested):
            contract = frozen[name]
            problem = _input_value_problem(
                LibrarySupportedInput(
                    name=name,
                    kind=contract.kind,
                    required=False,
                    minimum=contract.minimum,
                    maximum=contract.maximum,
                ),
                requested[name],
            )
            if problem is not None:
                raise StrategyLibraryMaterializationRefusedError(
                    f"requested input {name!r} does not fit target design "
                    f"{request.design_id!r}'s own declaration: {problem}"
                )

    def _require_direction_equivalence(
        self,
        request: StrategyMaterializationRequest,
        design: StrategyDesign,
        original: StrategyDesign,
    ) -> None:
        """The target must declare EXACTLY the directions the source declares.

        WHY THIS IS NOT ALREADY COVERED. The two direction criteria that run
        before it answer a DIFFERENT question, and both are blind to the case
        this rule exists for. The preview verifies the ONE direction the
        evaluation asks for against the version's own records, and the target's
        own declaration is checked to CONTAIN it -- so a LONG-only source
        materialized into a target that declares LONG *and* SHORT passes both,
        and the target would then reach native stages able to open short
        positions from source no version ever described that way. The version's
        own native evidence covers exactly the directions its design declared;
        nothing else vouches for another one.

        WHY SET EQUALITY AND NOT CONTAINMENT, in both directions. ADDING a
        direction runs logic the version never declared or observed. REMOVING
        one declares a strategy narrower than the source that is written, which
        is a target description no version carries either. The declared
        direction set is part of the immutable design the version was published
        from, so the comparison is set equality against THAT document -- read
        from the version's own provenance chain by `_original_design()`, never
        from the caller's request.

        ORDER IS DELIBERATELY NOT COMPARED: `declared_directions` is a set of
        members, and a design that lists the same members in a different order
        declares the same directions. Only comparison is order-insensitive; the
        message renders sorted labels so a refusal is deterministic.

        A DESIGN THAT DECLARES NONE IS BLOCKED HERE TOO. The legacy shape (no
        declaration at all) is refused rather than treated as agreement with
        the other side, and it is refused whichever side carries it: `None` is
        the ABSENCE of a declaration, not a set that happens to be compatible
        with anything.
        """
        source_labels = declared_direction_labels(original.declared_directions)
        target_labels = declared_direction_labels(design.declared_directions)
        if (
            source_labels is not None
            and target_labels is not None
            and set(target_labels) == set(source_labels)
        ):
            return
        raise StrategyLibraryMaterializationRefusedError(
            f"target design {request.design_id!r} must declare EXACTLY the direction set the "
            "design this version was published from declares, and it does not: target "
            f"[{_declared_direction_set_document(target_labels)}] vs source "
            f"[{_declared_direction_set_document(source_labels)}]. The source that is written "
            "is fixed and the version's own native evidence covers only the directions that "
            "design declared, so a target that ADDS a direction would run one no version "
            "ever described or verified, and a target that REMOVES one describes a narrower "
            "strategy than the source implements. A design that declares no direction is "
            "blocked rather than read as agreement, and the direction declaration must match "
            "in BOTH directions -- the requested direction being a member of the target's "
            "declaration is necessary and not sufficient"
        )

    def _require_intent_equivalence(
        self,
        request: StrategyMaterializationRequest,
        design: StrategyDesign,
        original: StrategyDesign,
    ) -> None:
        """The target must implement the SAME strategy logic as the version.

        The bytes written are the version's retained source, unmodified, so the
        target design is describing what that source DOES. A target whose
        behaviour, signals, execution settings, risk mode, required capabilities
        or parameter signature differ describes a DIFFERENT strategy, and
        materializing into it would run the version's code under a declaration
        no version ever carried -- with the same symbol and the same requested
        inputs, which is exactly the case a market-only comparison cannot see.

        THE MARKET IS DELIBERATELY OUTSIDE THIS COMPARISON. Reusing one logic on
        a new instrument is what the feature exists for, so the declared SYMBOL
        may differ from the version's original design; a symbol that does not
        match the REQUEST is refused by the criterion above, which is a
        different question. The timeframe is not restated here because the
        preview's own criterion compares the request against the version's
        recorded native evidence context and reports `unknown` for a different
        one -- see `_INTENT_COMPONENTS` for the full list of what is and is not
        compared.
        """
        differing = _differing_intent_components(original, design)
        if not differing:
            return
        raise StrategyLibraryMaterializationRefusedError(
            f"target design {request.design_id!r} does not implement the library version's own "
            "immutable design intent: "
            + ", ".join(differing)
            + " differ from the design this version was published from. Only the declared "
            "market symbol may change on reuse; the version's source is fixed, so a target "
            "whose logic, signals, execution settings, risk mode, required capabilities or "
            "parameter signature differ would run a strategy this version never described"
        )

    def _require_effective_inputs_supported(
        self,
        request: StrategyMaterializationRequest,
        design: StrategyDesign,
        record: LibraryVersionRecord,
        original: StrategyDesign,
    ) -> None:
        """The COMPLETE effective input set must fit the version's contract.

        WHY NOT JUST THE CALLER'S SUBSET, which is the gap this closes. A run
        configures more than what was named: every parameter the target design
        declares contributes its DEFAULT unless the caller overrides it, and the
        kernel-owned inputs (`InpMaxPositions`, `InpDiagnosticMode`,
        `InpFixedLot`, `InpRiskPerTrade`) follow from the design's own fields
        and are named by nobody. A caller that requested only `FastPeriod`
        therefore still runs with every other declared parameter AND with all
        four kernel inputs, and the two directions of the comparison below are
        both real:

        - an EFFECTIVE input the version's published supported-input contract
          never exposed is REFUSED, whichever layer produced it -- a requested
          value, a declared parameter's default, or a kernel-owned input derived
          from the design's own fields. The contract is the typed statement of
          what this version's source makes configurable; the source is fixed, so
          nothing else can vouch for an input the contract omits, and silently
          running one would bind an input this version never described;
        - a contract entry the TARGET cannot resolve is REFUSED rather than
          skipped: the design carries no declared parameter, no kernel-owned
          input and no requested value for something the version says it
          exposes, so the reuse would drop a declared input;
        - every resolved value is compared against the contract's declared KIND
          and BOUNDS, including values nobody requested. A default outside the
          contract is the case a requested-subset check cannot see at all.

        AN OMITTED INPUT IS INHERITED ONLY AT THE ORIGINAL'S PINNED VALUE (T3a).
        Publication may register a version whose contract lists only the inputs
        an author exposed -- an honest typed statement that the others are not
        configurable. An input the contract omits is therefore accepted only at
        the exact, same-typed value the version's ORIGINAL immutable design
        pins: its declared parameter default, or its kernel-owned value from
        `_kernel_input_values()` (both through `_effective_inputs(original,
        {})`). That grants no new configurability: the version was built and
        observed with that value. A different value, an input the original does
        not pin, or a caller REQUESTING an omitted input (asking to configure
        what the contract does not expose, even at the same value; the preview
        refuses that too) is refused by name, before any write. The value is
        proven from the original design only, never from the target or the
        source text.

        THE KERNEL-OWNED SET IS DERIVED, NOT RESTATED. `_kernel_input_values()`
        builds it from `AUTHORING_INPUT_NAMES` and raises when that tuple grows
        without an effective value, so a new kernel input cannot enter a run
        while the comparison silently ignores it.
        """
        declared = {item.name: item for item in record.manifest.supported_inputs}
        requested = dict(request.reuse.requested_inputs or {})
        effective = _effective_inputs(design, requested)
        pinned = _effective_inputs(original, {})
        unsupported: list[str] = []
        for name in sorted(name for name in effective if name not in declared):
            if name in requested:
                unsupported.append(f"{name} (requested by the caller)")
            elif name not in pinned:
                unsupported.append(f"{name} (no value pinned by the original design)")
            elif not _same_pinned_value(pinned[name], effective[name]):
                unsupported.append(
                    f"{name} (target value {effective[name]!r}, original pinned value "
                    f"{pinned[name]!r})"
                )
        if unsupported:
            raise StrategyLibraryMaterializationRefusedError(
                f"target design {request.design_id!r} would configure effective input(s) "
                f"{', '.join(unsupported)} that this version's published supported-input "
                "contract does not expose; an omitted input runs only at the exact value the "
                "version's original immutable design pins, and any other value -- requested "
                "by the caller, declared as a parameter default or owned by the audited "
                "kernel -- is refused rather than silently run"
            )
        for name, item in declared.items():
            if name not in effective:
                raise StrategyLibraryMaterializationRefusedError(
                    f"this version's published supported-input contract declares {name!r}, and "
                    f"target design {request.design_id!r} carries no effective value for it "
                    "(no declared parameter, no kernel-owned input and no requested value); "
                    "refusing rather than dropping an input the version exposes"
                )
            problem = _input_value_problem(item, effective[name])
            if problem is not None:
                raise StrategyLibraryMaterializationRefusedError(
                    f"the EFFECTIVE input {name!r} of target design {request.design_id!r} does "
                    f"not fit this version's published supported-input contract: {problem}. "
                    "The effective value is compared rather than only what the caller "
                    "requested, because an input the caller does not name is still configured "
                    "from the design's own declaration"
                )

        # The request is provenance, not an override channel: the current
        # authoring seam builds values from the immutable design plus the
        # separately supplied diagnostic mode and target-owned magic. Refuse
        # any value that the seam would not actually dispatch, before writing
        # source or recording an evaluation link that claims it was used.
        dispatched = build_authoring_input_map(design, diagnostic=False)
        unpropagated = sorted(
            name
            for name, value in effective.items()
            if name != _INPUT_MAGIC_NAME and dispatched.get(name) != value
        )
        if unpropagated:
            raise StrategyLibraryMaterializationRefusedError(
                f"requested/effective input(s) {', '.join(unpropagated)} do not equal the "
                "values the target design's authoring map actually dispatches; this reuse "
                "records evaluation provenance only for values that really reach the tester, "
                "and target-owned InpMagicNumber is supplied separately"
            )

    def _require_source_numeric_bounds(
        self,
        request: StrategyMaterializationRequest,
        target: StrategyDesign,
        source: StrategyDesign,
    ) -> None:
        """Recheck source-design numeric bounds, including legacy manifests.

        The published manifest may predate complete-bound enforcement. It is
        therefore not the authority for an already-published version's original
        numeric ceiling; only the version's frozen source design is.
        """
        original = _frozen_input_contract(source)
        effective = _effective_inputs(target, dict(request.reuse.requested_inputs or {}))
        for name, contract in original.items():
            if contract.kind not in ("integer", "float") or name not in effective:
                continue
            value = effective[name]
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise StrategyLibraryMaterializationRefusedError(
                    f"effective numeric input {name!r} is not a finite number for the source "
                    "design's immutable range"
                )
            if contract.minimum is not None and value < contract.minimum:
                raise StrategyLibraryMaterializationRefusedError(
                    f"effective input {name!r}={value!r} is below the original source design's "
                    f"lower bound {contract.minimum!r}; this reuse cannot widen source bounds"
                )
            if contract.maximum is not None and value > contract.maximum:
                raise StrategyLibraryMaterializationRefusedError(
                    f"effective input {name!r}={value!r} is above the original source design's "
                    f"upper bound {contract.maximum!r}; this reuse cannot widen source bounds"
                )

    # -- resolution, re-checked between the preview and the write ----------

    def _recheck_source(
        self,
        request: StrategyMaterializationRequest,
        preview: StrategyReusePreview,
        source: ResolvedVersionSource,
    ) -> tuple[str, bytes, LibraryVersionRecord]:
        """Re-read the version row and re-hash the blob AFTER the preview.

        WHY A SECOND READ AT ALL. The preview measured the version under one
        set of bytes; the write commits a set of bytes. Between them the row
        could have been superseded and the blob could have been replaced, so
        this is not a redundant SELECT -- it is the check that connects the two,
        and it fails CLOSED on any disagreement. `StrategyLibraryRepository.
        get_version()` re-derives the stored manifest's own digest and every
        canonical column beside it, so a row that no longer agrees with itself
        cannot be materialized either.

        The row is RETURNED, so the caller reports the identity and the digests
        the bytes were actually verified against. A DURABLE source has no local
        row yet: its verified durable identity is the row, and the blob is still
        re-hashed in the shared root.
        """
        version_id = preview.version_id
        if version_id is None:
            raise StrategyLibraryMaterializationRefusedError(
                "the preview carries no selected version, so there are no bytes to "
                "materialize; refusing rather than writing under an unidentified version"
            )
        try:
            record = (
                source.version
                if source.origin == "durable"
                else self._repository.get_version(version_id)
            )
        except (StrategyLibraryIntegrityError, StrategyLibraryContractError) as exc:
            raise StrategyLibraryMaterializationRefusedError(
                f"the stored row for version {version_id} no longer agrees with its own "
                f"recorded digests ({type(exc).__name__}); the bytes to materialize cannot be "
                "identified"
            ) from exc
        if record is None:
            raise StrategyLibraryMaterializationRefusedError(
                f"version {version_id} is no longer registered; nothing may be materialized "
                "from a version that is gone"
            )
        if record.manifest_sha256 != preview.manifest_sha256:
            raise StrategyLibraryMaterializationRefusedError(
                f"version {version_id}'s immutable manifest digest changed after it was "
                "previewed, so the selection a human confirmed is no longer the content on "
                "disk; refusing before writing"
            )
        if record.source_sha256 != preview.source_sha256:
            raise StrategyLibraryMaterializationRefusedError(
                f"version {version_id}'s retained source digest changed after it was "
                "previewed; refusing before writing"
            )
        try:
            source_bytes = self._artifacts.verify_source(record.source_sha256)
        except StrategyLibraryArtifactMissingError as exc:
            raise StrategyLibraryMaterializationRefusedError(
                f"version {version_id} records retained source {record.source_sha256}, and "
                "the configured artifact store does not contain that blob; nothing may be "
                "materialized from bytes that are unavailable"
            ) from exc
        except (StrategyLibraryArtifactIntegrityError, StrategyLibraryContractError) as exc:
            raise self._filesystem_refusal(exc) from exc
        if hashlib.sha256(source_bytes).hexdigest() != preview.source_sha256:
            raise StrategyLibraryMaterializationRefusedError(
                f"the bytes read from the managed artifact store do not hash to version "
                f"{version_id}'s source digest; refusing before writing"
            )
        try:
            content = source_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise StrategyLibraryMaterializationRefusedError(
                "the retained source is not UTF-8 text, so it cannot be authored as MQL5 "
                "source; refusing before writing"
            ) from exc
        return content, source_bytes, record

    # -- the destination: read back, then write or no-op -------------------

    def _existing_source_bytes(self, *, design_id: str, relpath: str) -> bytes | None:
        """The bytes already at the destination, or `None` when there are none.

        READ THROUGH THE CONFINED READER, never through a path this module
        builds itself: `read_project_file_bytes()` owns the shape check, the
        realpath containment under the design's own workspace and the
        not-a-file refusal, and it takes the DESIGN-ROOT-relative spelling the
        read surface speaks (`Experts/<name>.mq5`) while the write surface
        speaks the bare filename. The prefix is therefore the read surface's own
        convention, not a second path join with its own containment rules.

        A MISSING FILE AND A MISSING WORKSPACE ARE BOTH `None` here, and that is
        correct rather than lax: the question this answers is "what content is at
        the destination", and what follows decides what a `None` means. Before
        the write it means "there is nothing to compare against", and the
        exclusive create is what refuses a design whose workspace does not exist
        (with its own path refusal, by KIND). After the write it means the
        destination is GONE, and `_require_destination_bytes()` refuses to report
        a materialization for bytes that are not there. Nothing is written by
        this read other than nothing at all.
        """
        try:
            document = read_project_file_bytes(
                self._workspace(), design_id=design_id, relpath=f"Experts/{relpath}"
            )
        except ProjectFileNotFoundError:
            return None
        except FlowError as exc:
            raise self._filesystem_refusal(exc) from exc
        except (OSError, UnicodeError, ValueError, TypeError) as exc:
            raise self._filesystem_refusal(exc) from exc
        content = document.get("content")
        if not isinstance(content, bytes):
            raise StrategyLibraryMaterializationRefusedError(
                "the confined workspace read did not return file bytes, so the destination "
                "cannot be compared with the retained source; refusing before writing"
            )
        return content

    def _existing_source_refusal(
        self,
        request: StrategyMaterializationRequest,
        *,
        relpath: str,
        record: LibraryVersionRecord,
    ) -> StrategyLibraryMaterializationRefusedError:
        """The refusal for a destination that already holds DIFFERENT bytes.

        The message names the design, the filename and the version -- never the
        existing content, never a full path -- and states the remedy, because
        the alternative this rule replaces was a silent overwrite of authored or
        differently-sourced content.
        """
        return StrategyLibraryMaterializationRefusedError(
            f"target design {request.design_id!r} already holds {relpath!r} with bytes that "
            f"are not version {record.version_id}'s retained source. A materialization never "
            "overwrites a different source: authored content and another version's bytes both "
            "live at that exact path. An exact retry of this same version is a verified no-op; "
            "reuse a fresh DRAFTED design, or remove the existing file deliberately, to "
            "materialize into this one"
        )

    @staticmethod
    def _relpath_for(design: StrategyDesign) -> str:
        """`<strategy_id>.mq5`, the ONE filename the native path writes.

        Derived from the design's own immutable slug (`_STRATEGY_ID_PATTERN`
        admits no separator, no dot and no whitespace), so the value cannot
        carry a directory component. The exclusive writer derives the same name
        from the same immutable row and `_write()` REFUSES a reply that
        disagrees with it -- this one is the caller-side half of that
        agreement, kept so the refusal messages and the result document can name
        the filename without waiting for a write, and so a divergence between two
        readings of one row is a refusal rather than a silent second name.
        """
        relpath = f"{design.strategy_id}.mq5"
        if "/" in relpath or "\\" in relpath or relpath != Path(relpath).name:
            raise StrategyLibraryMaterializationRefusedError(
                "the target design's own strategy id does not produce a bare MQL5 filename; "
                "refusing rather than writing outside the design's Experts directory"
            )
        return relpath

    def _workspace(self) -> AuthoringWorkspace:
        """The native authoring context: this service's own roots, no clock."""
        return AuthoringWorkspace(
            conn=self._conn,
            workspace_root=self._workspace_root,
            kernel_root=self._kernel_root,
        )

    def _magic_authority(self) -> StrategyReuseMagicAuthority:
        """The target-owned identity authority, built from THIS service's OWN store.

        The store is the one the version's bytes were verified against, so the
        reuse link is recorded through the same sanctioned repository this
        service already resolves versions and evidence through -- there is no
        second construction of a library repository on this path, and no root an
        argument could name.
        """
        return StrategyReuseMagicAuthority(self._conn, artifacts=self._artifacts)

    def _write(
        self,
        request: StrategyMaterializationRequest,
        *,
        relpath: str,
        content: str,
        source_bytes: bytes,
        record: LibraryVersionRecord,
    ) -> None:
        """Create the verified bytes through the native authoring confinement.

        `write_project_file_exclusive` is the SAME write sandbox the ordinary
        LLM-authored path uses -- a safe design slug, realpath containment under
        the design's own `Experts/`, no symlink or junction on the target or any
        existing ancestor, never `Include/`, `.mq5` only, a DRAFTED row re-read
        inside the write lock -- with two deliberate differences: the destination
        is DERIVED from the target's own persisted `strategy_id` (this call passes
        no path at all), and the file is created with the OS's exclusive create,
        so an occupied destination is a refusal rather than a replacement.

        A destination that appeared between this service's own read and the
        exclusive create is exactly the case that made an overwrite possible, and
        it now lands here: identical bytes return as a verified no-op, and
        anything else is projected as the same refusal a pre-existing differing
        file gets.
        """
        try:
            outcome = write_project_file_exclusive(
                self._workspace(),
                design_id=request.design_id,
                content=content,
                pending_reuse=(
                    record.version_id,
                    record.manifest_sha256,
                    record.source_sha256,
                ),
            )
        except ProjectSourceConflictError as exc:
            raise self._conflicted_destination_refusal(
                request, relpath=relpath, record=record
            ) from exc
        except FlowError as exc:
            raise self._filesystem_refusal(exc) from exc
        except (OSError, UnicodeError, ValueError, TypeError) as exc:
            raise self._filesystem_refusal(exc) from exc
        if outcome.relpath != relpath:
            raise StrategyLibraryMaterializationRefusedError(
                f"the exclusive create reported destination {outcome.relpath!r} while target "
                f"design {request.design_id!r}'s own strategy id names {relpath!r}; refusing to "
                "report a materialization whose destination disagrees with the design whose "
                "intent and effective inputs were verified"
            )
        if outcome.created and outcome.bytes_written != len(source_bytes):
            raise StrategyLibraryMaterializationRefusedError(
                f"the exclusive create reported {outcome.bytes_written!r} bytes written for a "
                f"{len(source_bytes)}-byte retained source; refusing to report a "
                "materialization whose byte count disagrees with the bytes that were verified"
            )
        if outcome.content_sha256 != hashlib.sha256(source_bytes).hexdigest():
            raise StrategyLibraryMaterializationRefusedError(
                "the exclusive create reported a digest that is not the retained source's; "
                "refusing to report a materialization whose content this call cannot "
                "account for"
            )

    def _conflicted_destination_refusal(
        self,
        request: StrategyMaterializationRequest,
        *,
        relpath: str,
        record: LibraryVersionRecord,
    ) -> StrategyLibraryMaterializationRefusedError:
        """The refusal for a destination the EXCLUSIVE CREATE found occupied.

        Deliberately not the same sentence as `_existing_source_refusal()`: that
        one states a fact this call established by reading the file first (it
        holds different bytes), while this one states what the exclusive create
        itself found -- it was already occupied by something that is NOT this
        version's retained source -- including the case where it could not be
        read back at all. Both are the same decision, and neither overwrote
        anything.
        """
        return StrategyLibraryMaterializationRefusedError(
            f"the exclusive create for target design {request.design_id!r} found {relpath!r} "
            f"already occupied, and the confined read did not return version "
            f"{record.version_id}'s retained source, so this destination could not be "
            "materialized into and was NOT overwritten. An exact retry of this same version is "
            "a verified no-op; reuse a fresh DRAFTED design, or remove the existing file "
            "deliberately, to materialize into this one"
        )

    def _require_destination_bytes(
        self,
        request: StrategyMaterializationRequest,
        *,
        relpath: str,
        source_bytes: bytes,
        record: LibraryVersionRecord,
    ) -> None:
        """POST-READ the destination and hash it against the version's digest.

        WHY THE WRITE IS NOT ENOUGH BY ITSELF. The exclusive create proves the
        destination is one this service CREATED; it does not prove the bytes are
        still there when the result is composed. A concurrent writer that
        replaces the file between the create and this read is caught HERE, and
        the outcome is a refusal rather than a success document naming bytes that
        are no longer on disk. The check is byte equality against the retained
        blob AND equality of the recorded digest, so a decoder or a filesystem
        that translated anything on the way through is a refusal too, never a
        silently different file reported under the original's digest.

        It runs on the no-op path as well, because the reported outcome is a
        statement about the DESTINATION either way -- and the read is the same
        confined reader the comparison used, so this cannot confirm a file the
        service would not be allowed to read.
        """
        destination = self._existing_source_bytes(design_id=request.design_id, relpath=relpath)
        if destination is None:
            raise StrategyLibraryMaterializationRefusedError(
                f"target design {request.design_id!r} does not hold {relpath!r} after the "
                "materialization reported it, so this call cannot verify the bytes it would "
                "be reporting"
            )
        if destination != source_bytes or (
            hashlib.sha256(destination).hexdigest() != record.source_sha256
        ):
            raise StrategyLibraryMaterializationRefusedError(
                f"the bytes at {relpath!r} under target design {request.design_id!r} do not "
                f"hash to version {record.version_id}'s retained source digest after the "
                "write, so no materialization is reported for them"
            )

    @staticmethod
    def _filesystem_refusal(exc: Exception) -> StrategyLibraryMaterializationRefusedError:
        """A filesystem refusal, reported by KIND and never by message.

        The path refusals of the write sandbox name the path they refused, and
        an `OSError` IS its path; an MCP caller gets neither. The diagnostic is
        written to the server log instead, exactly as the preview's
        source-integrity criterion already does for the same reason.
        """
        logger.error(
            "strategy library materialization refused by the managed filesystem: %s: %s",
            type(exc).__name__,
            exc,
        )
        return StrategyLibraryMaterializationRefusedError(
            "the managed filesystem refused this materialization "
            f"({type(exc).__name__}); the underlying diagnostic is logged server-side because "
            "it names a location. Nothing was materialized"
        )


# --- Module-level helpers ------------------------------------------------


def _catalog_columns(record: object) -> dict[str, object]:
    """Every column of a catalog record except its database-local integer key."""
    return {
        name: getattr(record, name)
        for name in record.__dataclass_fields__  # type: ignore[attr-defined]
        if name != "id"
    }


def _declared_direction_set_document(labels: tuple[str, ...] | None) -> str:
    """One declared direction set as refusal text: sorted labels, or `none`.

    TOTAL over the two states a declaration can be in (`None` is the ABSENCE of
    a declaration, not an empty set), so the refusal can report BOTH sides of a
    mismatch without a branch per side. Sorted rather than declaration order,
    because the two sides are compared as SETS and a message whose wording
    depended on the order an author happened to list two members would make an
    identical disagreement read differently between runs.
    """
    return "none" if labels is None else ", ".join(sorted(labels))


def _intent_components(design: StrategyDesign) -> dict[str, object]:
    """The comparable projection of a design's immutable intent.

    Every entry is a plain tuple or string so two designs can be compared by
    equality without any model-specific logic, and the keys are EXACTLY
    `_INTENT_COMPONENTS`. A component added to that tuple without an entry here
    raises rather than comparing equal: a silent omission would read as
    agreement, which is the failure mode this whole helper exists to prevent.
    """
    components: dict[str, object] = {
        "behavior": design.behavior,
        "signals": (
            design.signals.entry_description,
            design.signals.exit_description,
        ),
        "execution": (
            str(design.execution.evaluate_on),
            design.execution.max_positions,
            design.execution.max_continuous_exposure_bars,
        ),
        "risk_mode": str(design.risk.mode),
        "capabilities": tuple(
            (item.name, str(item.tier)) for item in design.required_capabilities
        ),
        "parameter_signature": tuple(
            (item.name, str(item.type)) for item in design.parameters
        ),
    }
    missing = [name for name in _INTENT_COMPONENTS if name not in components]
    if missing:
        raise StrategyLibraryMaterializationRefusedError(
            "this build's intent-component list has grown and this module cannot project "
            + ", ".join(missing)
            + "; refusing rather than comparing an incomplete projection of two designs"
        )
    return components


def _differing_intent_components(
    original: StrategyDesign, target: StrategyDesign
) -> tuple[str, ...]:
    """The intent components the target does NOT reproduce, in canonical order."""
    left = _intent_components(original)
    right = _intent_components(target)
    return tuple(name for name in _INTENT_COMPONENTS if left[name] != right[name])


def _same_pinned_value(pinned: object, candidate: object) -> bool:
    """Whether `candidate` is exactly the original's pinned value, type included.

    `bool` is never `int` here (`True == 1` in Python), `1` is not `1.0`, and a
    non-finite float matches nothing, so an inherited input cannot drift by type.
    """
    if type(pinned) is not type(candidate):
        return False
    if isinstance(pinned, float) and not (
        math.isfinite(pinned) and math.isfinite(candidate)  # type: ignore[arg-type]
    ):
        return False
    return pinned == candidate


def _effective_inputs(
    design: StrategyDesign, requested: Mapping[str, object]
) -> dict[str, object]:
    """Everything a run of this design would actually configure.

    Three layers, in precedence order: each declared parameter's own DEFAULT,
    the kernel-owned inputs the design's fields derive, and finally the caller's
    requested values. The defaults are the layer a requested-subset check never
    sees, and they are the reason a "did the caller ask for something legal"
    test is not the same question as "will this run be legal".
    """
    effective: dict[str, object] = {item.name: item.default for item in design.parameters}
    effective.update(_kernel_input_values(design))
    effective.update(requested)
    return effective
