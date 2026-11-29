"""Publication service for the reusable strategy library (feature
`reusable-strategy-library`, work unit T2).

WHAT THIS MODULE IS. The one place an EXISTING native authorship becomes an
immutable library version. It composes three authorities and duplicates none of
them:

- `rtb.storage.strategy_library` owns the rows, the managed artifact store and
  every digest rule;
- `rtb.flow` owns the workspace layout, the compile receipt, the generation
  authority and the static checker;
- `rtb.storage.strategy_designs`/`campaigns`/`generation_attempts` own the
  native identities this module only READS.

WHY IT RESOLVES INSTEAD OF ACCEPTING. Nothing here takes a path, a source blob
or a version id from a caller. A caller names three TRUSTED native identities
(design, campaign, candidate) and the service re-derives everything else from
authority: the exact original authored source from the selected generation
seed, the instrumented source and binary currently in the workspace, the fresh
compile receipt, the kernel dependency digests and version, the minted code
digest, and the campaign/candidate ownership. The digest of that whole
resolution is the reusable identity. That is what makes "an independently
hashed original plus an unrelated valid compilation receipt" impossible to
assemble: there is no code path here that can pair one authority's source
digest with another authority's receipt.

THE AUTHORED/INSTRUMENTED SPLIT IS THE POINT OF THE RESOLVER. When a generation
attempt exists, the ORIGINAL comes from the seed's `authored_source` (verified
against its own `authored_source_sha256`) and the workspace's instrumented bytes
are kept only as a digest. When no attempt exists the workspace `.mq5` IS the
authored source -- and the resolver refuses a source that carries the
instrumentation wrappers, because instrumented bytes must never be filed as a
reusable original.

WHY STATIC EVIDENCE IS RE-DERIVED AND THE OTHER EVIDENCE IS RESOLVED. A
static check is a PURE deterministic function of the two artifacts this chain
already pins (the retained authored source and the frozen design JSON), so
re-running it is a measurement of exactly those bytes with no terminal involved.
A semantic verdict needs a diagnostic-mode backtest, which this module must
never run: there is no terminal seam here at all. So the semantic verdict is
read from the DURABLE ATTESTATION the native mint boundary wrote (migration
088). Neither verdict is accepted from a caller -- this service has no
parameter through which one can arrive -- which is what makes a fabricated
qualification unrepresentable rather than merely discouraged.

SMOKE QUALIFIES ONLY THROUGH A SUBJECT-BOUND NATIVE RECEIPT (work unit T3.1),
and that was a finding before it was a feature. The candidate's own
`transition_log` row is NOT smoke evidence and never becomes any:

- the row stores `(from_state, to_state, reason, occurred_at_utc)` and no
  source digest, no binary digest, no receipt and no report, so it can never be
  bound to the instrumented source and EX5 a version pins;
- `rtb.campaign.machine.transition()` is PUBLIC and refuses only the
  write-once targets (OOS, the three robustness gates, `OPTIMIZED`,
  `APPROVED_FOR_DEMO`). `SMOKE_TEST_PASSED` is not among them, so any caller
  holding a `COMPILED` candidate and a usage snapshot can write that exact row
  with no report behind it, and `TransitionLogRepository.append()` can write it
  directly. `record_smoke_result()` derives its verdict from a real parsed
  tester report, but it is one writer among several rather than the only one.

So a `SMOKE_TEST_PASSED` row is retained as HISTORICAL CONTEXT ONLY and reported
`unavailable`, never `passed` -- and it is read ONLY when the authorship has no
native receipt at all. The qualifying source is the migration-089 receipt the
smoke run itself wrote: `verify_smoke()` hashes the instrumented source, the
compiled binary and the fresh compile receipt on BOTH sides of its injected
smoke seam, refuses a run whose subject changed underneath it, and hands the
observed result here. `freeze_and_mint` still deliberately does not gate on
smoke, so a `GENERATED` candidate is not smoke evidence and this module never
treats it as any -- and the observation is bound to a candidate only at
PUBLICATION time, because the qualifying run happens before the mint and has no
candidate yet.

FAILURE IS NOT HIDDEN AND NOT FATAL TO THE MINT. `mint_publication_sink()`
builds the boundary `rtb.flow.verification.freeze_and_mint()` optionally calls
AFTER a successful mint; a failure there is returned as a separate publication
outcome and never changes the native result. Retrying means calling this
service again -- there is no code path here that mints, compiles or runs a
backtest, so a retry cannot repeat research.

ONE SMOKE RUN LEAVES TWO ROWS, AND THE ORDER IS THE MECHANISM. The run records
a CLAIM before it executes and its OBSERVATION after, both under one run
identity the run itself minted. The claim carries no verdict; what it carries is
causality. Before it existed, a run whose result never became durable left no
trace at all, so the previous reading stayed at the head of the history and a
later reader presented a superseded PASS as the current one -- qualifying a
version on a measurement it had already replaced. Now the newest row about an
artifact pair is a claim while that run's result is outstanding, and the read
path reports the check as unqualified rather than falling back. A newer
successful run settles it, because rows are ordered by when they were written.

LAYERING. `rtb.flow` does not import this package; the dependency points one
way, which is why the mint boundary takes an injected sink (a `Protocol`) rather
than reaching for this module.

AN OBSERVATION OWES ITS CLAIM, AND A READ IS AS NEW AS THE NEWEST ROW. Two
consequences of the same rule, both enforced by the storage layer rather than by
this service's good behaviour: `register_native_smoke_receipt()` refuses an
`observed` row whose run has no `claimed` predecessor, or whose predecessor
names different artifacts (checked inside the INSERT's transaction, and pinned
structurally by migration 089's trigger). And `qualification_for_version()`
re-derives the smoke check from those rows instead of trusting the stored
evidence snapshot alone, so a newer durable CLAIM already unqualifies a version
BEFORE anybody retries the registration -- the retry that used to be the only way
the read could catch up.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from typing import Any, NamedTuple

from rtb.campaign.manifest import hash_ea_source
from rtb.dependency_timeframes import has_relative_declarations
from rtb.flow.errors import FlowError
from rtb.flow.generation import _kernel_hashes, _verify_kernel_integrity
from rtb.flow.models import ParameterType, PositionSizingMode, StrategyDesign
from rtb.flow.staticcheck import (
    _RESERVED_INPUT_TYPES,
    _run_limit_verification_static_checks,
    run_static_checks,
)
from rtb.flow.verification import (
    MintPublicationRequest,
    SmokeEvidenceClaim,
    SmokeEvidenceObservation,
    SmokeEvidenceRequest,
    _hash_ex5,
    _read_compile_receipt,
    _read_kernel_version_from_workspace,
    _requires_limit_verification,
    _resolve_artifact_paths,
    _verify_baked_limit_generation,
)
from rtb.flow.workspace_paths import _check_no_symlink_ancestor, _is_symlink_or_junction
from rtb.storage.authored_revisions import AuthoredRevisionRepository, authored_revision_sha256
from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    Candidate,
    CandidateRepository,
    TransitionLogRepository,
)
from rtb.storage.db import transaction
from rtb.storage.errors import StorageError
from rtb.storage.generation_attempts import (
    GenerationAttempt,
    GenerationAttemptRepository,
    GenerationSeed,
)
from rtb.storage.strategy_designs import StrategyDesignRecord, StrategyDesignRepository
from rtb.storage.strategy_library import (
    LIBRARY_CHECK_KINDS,
    LibraryDependency,
    LibraryDependencyManifest,
    LibraryNativeSmokeReceiptRecord,
    LibraryRegistrationPendingRecord,
    LibrarySemanticAttestationRecord,
    LibrarySupportedInput,
    LibraryTechnicalEvidenceRecord,
    PreparedLibraryRow,
    StrategyLibrary,
    StrategyLibraryArtifactStore,
    StrategyLibraryConflictError,
    StrategyLibraryContractError,
    StrategyLibraryIntegrityError,
    StrategyLibraryPublicationRepository,
    build_version_manifest,
    prepare_native_smoke_claim_row,
    prepare_technical_evidence_row,
    prepared_row_from_values,
    sha256_hex,
    version_manifest_payload,
)
from rtb.strategy_library.models import (
    CheckDetail,
    CheckQualification,
    NativeAuthorshipProvenance,
    NativeSmokeClaim,
    NativeSmokeObservation,
    ProvenanceMismatchError,
    ProvenanceUnavailableError,
    PublicationContractError,
    PublicationMetadata,
    PublicationNotFoundError,
    PublicationResult,
    SemanticObservation,
    TechnicalEvidenceObservation,
    TechnicalQualification,
    declared_direction_labels,
)
from rtb.strategy_library.origins import OriginRegistrationError, register_origin

__all__ = [
    "AUTHORING_INPUT_NAMES",
    "CATALOGUE_ORIGIN_DEFERRED",
    "CATALOGUE_ORIGIN_UNAVAILABLE",
    "StrategyLibraryPublicationService",
    "qualification_from_evidence",
    "verify_reuse_dispatch_provenance",
]

CATALOGUE_ORIGIN_UNAVAILABLE = "catalogue_origin_unavailable"
DURABLE_RETENTION_DEFERRED = "durable_retention_deferred"
DURABLE_UPDATE_PENDING = "durable_update_pending"
DURABLE_AUTHORITY_UNAVAILABLE = "durable_authority_unavailable"
"""Why a publication is not visible from a shared catalogue: the index failed.

A STABLE, PATH-FREE CODE on purpose. The publication succeeded and the shared
reference did not, so the honest report is one of bounded vocabulary rather than
a repr of the fault: an internal filesystem path in a public payload is a leak,
and the fault itself is already visible in the local logs.
"""

CATALOGUE_ORIGIN_DEFERRED = "catalogue_origin_deferred"
"""Why a publication is not visible from a shared catalogue: a transaction is open.

This service will not commit or roll back a caller's transaction to make its own
reference durable, so an observation taken while one is open claims nothing and
is repaired by the next publication replay rather than by a forced commit.
"""
AUTHORING_INPUT_NAMES: tuple[str, ...] = (
    "InpMaxPositions",
    "InpRiskPerTrade",
    "InpFixedLot",
    "InpDiagnosticMode",
)
"""Kernel-owned inputs every authored design already carries.

A supported-input contract may name a declared design parameter or one of
these; it may not name anything else. Exposing an input that does not exist
would be a false statement about what a later evaluation can configure, which is
the same class of error as guessing a name -- and it is cheap to refuse.

The KIND of each one is not restated here: it is derived from
`rtb.flow.staticcheck._RESERVED_INPUT_TYPES`, the table that binds a reserved
input's declared MQL5 type. Two tables would drift, and the drifted one would be
this one.
"""

_LIBRARY_KIND_BY_MQL5_TYPE: dict[str, str] = {
    "bool": "boolean",
    "double": "float",
    "int": "integer",
    "long": "integer",
}
"""The one mapping from an MQL5 declared type to a library input kind."""

_PARAMETER_KIND_BY_TYPE: dict[ParameterType, str] = {
    ParameterType.INT: "integer",
    ParameterType.DOUBLE: "float",
}
"""The one mapping from a `ParameterDefinition.type` to a library input kind."""


class _FrozenInput(NamedTuple):
    """One input's kind and numeric domain as the FROZEN DESIGN defines it.

    `minimum`/`maximum` are `None` together for a non-numeric input, where a
    numeric bound would be a statement the design cannot support.
    """

    kind: str
    minimum: float | None = None
    maximum: float | None = None


def _kernel_input_kind(name: str) -> str:
    """The library kind of a kernel-owned input, derived from the flow table."""
    mql5_type = _RESERVED_INPUT_TYPES.get(name)
    kind = None if mql5_type is None else _LIBRARY_KIND_BY_MQL5_TYPE.get(mql5_type)
    if kind is None:
        raise PublicationContractError(
            f"kernel-owned input {name!r} declares MQL5 type {mql5_type!r}, which this library "
            "has no input kind for"
        )
    return kind


def _frozen_input_contract(design: StrategyDesign) -> dict[str, _FrozenInput]:
    """Every input the design legitimately exposes, with its frozen kind/range.

    A declared parameter's range is its own `minimum`/`maximum`. A kernel-owned
    input's range is the design field it populates: `execution.max_positions`,
    `PositionSizing`'s lot clamps for a FIXED_LOT design (below, the frozen
    `InpFixedLot` contract is exactly the 0.0 sentinel a non-FIXED_LOT mode
    dispatches on every run), and the design's frozen `risk_per_trade` (so a
    fixed-lot design exposes a zero-width risk range rather than a range it does
    not permit).
    """
    contract: dict[str, _FrozenInput] = {}
    for parameter in design.parameters:
        kind = _PARAMETER_KIND_BY_TYPE.get(parameter.type)
        if kind is None:
            raise PublicationContractError(
                f"design parameter {parameter.name!r} declares type "
                f"{parameter.type!r}, which this library has no input kind for"
            )
        contract[parameter.name] = _FrozenInput(
            kind=kind,
            minimum=float(parameter.minimum),
            maximum=float(parameter.maximum),
        )
    contract["InpMaxPositions"] = _FrozenInput(
        kind=_kernel_input_kind("InpMaxPositions"),
        minimum=1.0,
        maximum=float(design.execution.max_positions),
    )
    contract["InpDiagnosticMode"] = _FrozenInput(kind=_kernel_input_kind("InpDiagnosticMode"))
    risk = design.risk
    fixed_lot_is_the_mode = risk.mode is PositionSizingMode.FIXED_LOT
    if fixed_lot_is_the_mode:
        contract["InpFixedLot"] = _FrozenInput(
            kind=_kernel_input_kind("InpFixedLot"),
            minimum=0.0 if risk.min_lot is None else float(risk.min_lot),
            maximum=float(risk.fixed_lot if risk.max_lot is None else risk.max_lot),
        )
    else:
        # A non-FIXED_LOT mode never configures a lot: the dispatched value is
        # the 0.0 sentinel on every run (`_kernel_input_values` in
        # `rtb.strategy_library.materialization` and
        # `build_authoring_input_map` agree). The min_lot/max_lot clamps bound
        # the LOTS THE SIZER MAY CHOOSE, not this input, so publishing them as
        # the input's own range would refuse the sentinel the design actually
        # dispatches. The frozen contract is therefore exactly the sentinel.
        contract["InpFixedLot"] = _FrozenInput(
            kind=_kernel_input_kind("InpFixedLot"),
            minimum=0.0,
            maximum=0.0,
        )
    contract["InpRiskPerTrade"] = _FrozenInput(
        kind=_kernel_input_kind("InpRiskPerTrade"),
        minimum=0.0,
        maximum=float(0.0 if risk.risk_per_trade is None else risk.risk_per_trade),
    )
    for name in AUTHORING_INPUT_NAMES:
        if name not in contract:
            raise PublicationContractError(
                f"kernel-owned input {name!r} was not given a frozen contract; every entry of "
                "AUTHORING_INPUT_NAMES must have one"
            )
    return contract


_SMOKE_TRADES_TOKEN = re.compile(r"(?:^|:)trades=(\d+)(?::|$)")
"""The `trades=<n>` token `record_smoke_result()` writes into its reason.

Read for DISCLOSURE only, and never as a verdict: the number belongs to a
lifecycle row that can qualify nothing (see `_native_smoke_observation()`), so
it is reported as historical context beside an `unavailable` state. A
caller-supplied `reason=` override can replace the text entirely, which is
exactly why nothing here depends on it.
"""


def _smoke_trades(reason: str) -> int | None:
    """The trade count the native smoke transition reported, when it said one."""
    match = _SMOKE_TRADES_TOKEN.search(reason)
    return None if match is None else int(match.group(1))

_INSTRUMENTATION_MARKERS = ("// RTB_GENERATION_INPUT_SHA256=", "RTBUserOnTick()")
"""The two marks `instrument_mql_lifecycle()` always leaves behind.

BOTH must be present before this module concludes a source is instrumented:
either alone can plausibly appear in hand-written code, and refusing a
legitimate authorship over one string would be an outage rather than a guard.
"""


def _require_text(value: object, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PublicationContractError(f"{field} must be a non-empty string")
    return value


def _looks_instrumented(source: str) -> bool:
    """Whether `source` carries the audited generation instrumentation."""
    return all(marker in source for marker in _INSTRUMENTATION_MARKERS)


class StrategyLibraryPublicationService:
    """Resolve one native authorship and publish it as an immutable version.

    Constructed from the four things every operation needs: the connection, the
    APPLICATION-selected artifact store, and the two workspace roots. No clock
    is held: every entry point takes `now_utc` explicitly, mirroring
    `freeze_and_mint()`'s own injection contract, so a test can pin time and a
    caller cannot have one written on its behalf.
    """

    def __init__(
        self,
        *,
        conn: sqlite3.Connection,
        artifacts: StrategyLibraryArtifactStore,
        workspace_root: str | Path,
        kernel_root: str | Path,
        durable_authority=None,
    ) -> None:
        from rtb.strategy_library.authority import DurableVersionAuthority

        if durable_authority is not None and not isinstance(
            durable_authority, DurableVersionAuthority
        ):
            raise PublicationContractError(
                "durable_authority must be a DurableVersionAuthority or None")
        if not isinstance(artifacts, StrategyLibraryArtifactStore):
            raise PublicationContractError(
                "artifacts must be a StrategyLibraryArtifactStore built from an "
                "application-selected root; publication cannot commit without a verified "
                "artifact boundary"
            )
        self._conn = conn
        self._artifacts = artifacts
        self._workspace_root = Path(workspace_root)
        self._kernel_root = Path(kernel_root)
        self._library = StrategyLibrary(conn, artifacts=artifacts)
        self._publication = StrategyLibraryPublicationRepository(conn)
        self._durable = durable_authority

    # -- read-only accessors ----------------------------------------------

    @property
    def connection(self) -> sqlite3.Connection:
        """The connection every resolution reads through.

        Exposed so an MCP adapter can run the SAME campaign/design binding
        checks the native authoring tools run, without opening a second
        connection to the same database.
        """
        return self._conn

    @property
    def durable_authority(self):
        """The injected program-owned durable version authority, or `None` (T4b1b).

        `None` -- every existing direct caller -- keeps this service exactly as it
        was: nothing durable is written and no durable status is reported.
        """
        return self._durable

    @property
    def library(self) -> StrategyLibrary:
        """The sanctioned version writer this service publishes through."""
        return self._library

    @property
    def artifact_root(self) -> Path:
        """The application-selected root the retained source blobs live under.

        Read-only, and the only way to observe WHERE publication writes without
        reaching into a private attribute -- the location is application state,
        so a composition root can be checked against it and no caller can set it.
        """
        return self._artifacts.root

    @property
    def kernel_root(self) -> Path:
        """The audited kernel root this service resolves dependency digests against.

        Exposed for the same reason `artifact_root` is: a READ-ONLY caller that
        must re-check a version's pinned dependency set (the reuse preview, work
        unit T3) needs the same application-selected root publication used, and
        it must not have to guess it or accept one from a request. Python's
        "private attribute" convention is not a boundary -- this is.
        """
        return self._kernel_root

    @property
    def workspace_root(self) -> Path:
        """The generation workspace root this service resolves designs under.

        Exposed for the same reason `artifact_root` and `kernel_root` are: the
        confined MATERIALIZATION (work unit T4b, part 1) must write through
        `rtb.flow.authoring.write_project_file_exclusive` into the SAME workspace the
        native authoring tools use, and that root is application state a
        composition root selected -- never a request argument. A second copy of
        it would be a second contract, and the one a caller trusted would be
        whichever they happened to open.
        """
        return self._workspace_root

    # -- provenance resolution --------------------------------------------

    def resolve_provenance(
        self, *, design_id: str, campaign_id: str, candidate_id: str
    ) -> NativeAuthorshipProvenance:
        """Resolve and verify the complete native authorship chain.

        Every failure is typed: `ProvenanceUnavailableError` when a fact simply
        does not exist yet (no design row, a design that never minted, a missing
        workspace artifact, an unusable compile receipt), and
        `ProvenanceMismatchError` when two resolved facts disagree with each
        other. Nothing partial is ever returned, so a caller cannot persist a
        chain assembled from unrelated authorities.
        """
        design_key = _require_text(design_id, field="design_id")
        campaign_key = _require_text(campaign_id, field="campaign_id")
        candidate_key = _require_text(candidate_id, field="candidate_id")
        record = StrategyDesignRepository(self._conn).get(design_key)
        if record is None:
            raise ProvenanceUnavailableError(
                f"native design {design_key!r} is not registered; publication cannot describe "
                "authorship that does not exist"
            )
        try:
            design = StrategyDesign.model_validate_json(record.design_json)
        except ValueError as exc:
            raise ProvenanceUnavailableError(
                f"native design {design_key!r} records an unusable design document: {exc}"
            ) from exc
        campaign = self._campaign(campaign_key)
        if record.campaign_id != campaign.id:
            raise ProvenanceMismatchError(
                f"design {design_key!r} belongs to campaign row {record.campaign_id!r}, not to "
                f"the named campaign {campaign.campaign_id!r}"
            )
        if record.candidate_id is None or record.status != "GENERATED":
            raise ProvenanceUnavailableError(
                f"design {design_key!r} has not minted (status {record.status!r}, candidate "
                f"{record.candidate_id!r}); only a minted authorship can be published"
            )
        candidate = self._candidate(candidate_key)
        self._require_native_ownership(
            record, campaign=campaign, candidate=candidate, design_key=design_key
        )
        if _requires_limit_verification(design):
            try:
                mq5_path, ex5_path, design_root = _resolve_artifact_paths(
                    self._workspace_root, design_key, design.strategy_id,
                )
                generations = GenerationAttemptRepository(self._conn)
                selected = generations.selected(candidate_key)
                _, instrumented_sha, ex5_sha = _verify_baked_limit_generation(
                    generations, design, design_id=design_key, candidate_id=candidate_key,
                    attempt_id=selected.attempt_id, mq5_path=mq5_path, ex5_path=ex5_path,
                    design_root=design_root,
                )
            except (FlowError, ValueError, OSError) as exc:
                raise ProvenanceUnavailableError(f"baked LIMIT proof unavailable: {exc}") from exc
            # In this lane the selected generation's seed/code authority is
            # the native compile witness; no authored receipt describes this pair.
            compile_source_sha, compile_ex5_sha = instrumented_sha, ex5_sha
        else:
            instrumented_sha, ex5_sha, receipt, design_root, mq5_path = self._resolve_artifacts(
                record, design=design, workspace_root=self._workspace_root
            )
            if receipt["source_sha256"] != instrumented_sha or receipt["ex5_sha256"] != ex5_sha:
                raise ProvenanceMismatchError(
                    f"the compile receipt for design {design_key!r} does not describe the current "
                    "workspace source and binary; a receipt that is unrelated to the artifact it "
                    "would vouch for is not provenance"
                )
            compile_source_sha = str(receipt["source_sha256"])
            compile_ex5_sha = str(receipt["ex5_sha256"])
        if record.code_sha256 != ex5_sha:
            raise ProvenanceMismatchError(
                f"design {design_key!r} minted code digest {record.code_sha256!r}, which is not "
                f"the digest of the compiled artifact on disk ({ex5_sha!r})"
            )
        kernel_files, kernel_version = self._resolve_kernel(design_root)
        attempt, seed = self._resolve_generation_authority(
            self._conn,
            design_key=design_key,
            candidate_key=candidate_key,
            ex5_sha256=ex5_sha,
        )
        if attempt is not None and seed is not None:
            authored_source, authored_sha, indicator_dependencies = self._authored_from_seed(
                seed, instrumented_sha256=instrumented_sha, run_timeframe=design.market.timeframe
            )
            generation_input_sha256: str | None = attempt.generation_input_sha256
        else:
            (
                authored_source,
                authored_sha,
                indicator_dependencies,
            ) = self._workspace_authored_source(
                mq5_path, instrumented_sha256=instrumented_sha,
                run_timeframe=design.market.timeframe
            )
            generation_input_sha256 = None
        return NativeAuthorshipProvenance(
            design_id=design_key,
            campaign_id=campaign_key,
            campaign_row_id=campaign.id,
            candidate_id=candidate_key,
            candidate_row_id=candidate.id,
            strategy_id=design.strategy_id,
            symbol=design.market.symbol,
            timeframe=design.market.timeframe,
            authored_source=authored_source,
            authored_source_sha256=authored_sha,
            instrumented_source_sha256=instrumented_sha,
            ex5_sha256=ex5_sha,
            receipt_source_sha256=compile_source_sha,
            receipt_ex5_sha256=compile_ex5_sha,
            kernel_version=kernel_version,
            kernel_files=kernel_files,
            indicator_dependencies=indicator_dependencies,
            generation_attempt_id=None if attempt is None else attempt.attempt_id,
            generation_input_sha256=generation_input_sha256,
            declared_directions=self._declared_directions(design),
        )

    @staticmethod
    def _declared_directions(design: StrategyDesign) -> tuple[str, ...] | None:
        """The direction declaration this authorship carries, in library labels (T4a).

        READ FROM THE DESIGN AND NOWHERE ELSE. `StrategyRequest.directions` is not
        the design, the source text is not the design, and no lifecycle state
        carries a direction at all -- so a server that filled this in from any of
        them would be inventing the author's declaration. `None` (no declaration)
        is passed through as `None`, which is what keeps an undeclared chain's
        provenance document -- and therefore its digest, its version identity and
        every already-published row -- byte-for-byte what it was.

        `PublicationContractError` from a value this library cannot label is
        allowed to propagate: a direction the canonical vocabulary cannot express
        must fail the resolution rather than be dropped from a chain that claims
        to describe the design.
        """
        return declared_direction_labels(design.declared_directions)

    # -- publication -------------------------------------------------------

    def register_native_authorship(
        self,
        *,
        design_id: str,
        campaign_id: str,
        candidate_id: str,
        now_utc: str,
        metadata: PublicationMetadata | None = None,
    ) -> PublicationResult:
        """Publish (or complete) the library version for one native authorship.

        ONE entry point covers every path deliberately, and the state that
        decides which one applies is whether a version ALREADY EXISTS for the
        resolved provenance chain:

        - no version yet, complete metadata -- publish the immutable version and
          record the checks the DURABLE NATIVE SOURCES supply;
        - no version yet, incomplete metadata -- record a durable
          `registration_pending` item and guess NOTHING;
        - a version already exists -- LINK and refresh the native observations.
          The metadata is then moot (it was confirmed at first publication);
          metadata that is supplied and contradicts the pinned version is
          refused rather than redefining it.

        NO VERDICT IS ACCEPTED FROM A CALLER, and that is the whole shape of
        this signature: there is no `evidence` parameter, no `semantic`
        parameter and no digest a caller may substitute. Every observation this
        call records is re-derived from authority:

        - `compile` -- the fresh compile receipt the chain already had to match;
        - `static`  -- a pure re-run over the retained authored bytes;
        - `semantic` -- the DURABLE attestation the native mint boundary wrote,
          replayed from storage (never restated);
        - `smoke`  -- the subject-bound native receipt the smoke run itself
          wrote (migration 089), matched in full against this chain's
          instrumented source, compiled binary, compile receipt, identity,
          market, kernel and generation attempt. WITHOUT such a receipt the
          candidate's own native lifecycle record is the only durable source
          that exists, it carries no digest and a public transition can write
          it, so it is retained as historical context and reported `unavailable`
          rather than as a PASS.

        A check with no such source is recorded as `missing` or `unavailable`,
        and the version is retained while staying non-eligible. Nothing here is
        derivable by forging a payload, which is the point: the previous
        signature let a caller declare a smoke PASS and the exact public
        digests for it, and a declaration like that is indistinguishable from a
        fabricated qualification.

        This is also the retry path, and the reason a retry is safe: nothing here
        mints, compiles or runs a backtest.
        """
        return self._register(
            design_id=design_id,
            campaign_id=campaign_id,
            candidate_id=candidate_id,
            now_utc=now_utc,
            metadata=metadata,
            attested_semantic=None,
        )

    def _register(
        self,
        *,
        design_id: str,
        campaign_id: str,
        candidate_id: str,
        now_utc: str,
        metadata: PublicationMetadata | None,
        attested_semantic: SemanticObservation | None,
    ) -> PublicationResult:
        """Publish locally, then register this database's shared catalogue origin.

        THE ORDER IS THE CONTRACT. `db.connect()` opens in true autocommit mode
        (`isolation_level=None`) and every writer reached below closes its own
        `transaction()`, so the local publication has already COMMITTED by the
        time this returns -- which is what lets a failed origin be a VISIBILITY
        warning instead of a lost mint. Nothing is rolled back here, no caller
        transaction is committed or rolled back, and no LOCAL failure is caught:
        only an origin registration fault is.
        """
        result = self._register_local(
            design_id=design_id,
            campaign_id=campaign_id,
            candidate_id=candidate_id,
            now_utc=now_utc,
            metadata=metadata,
            attested_semantic=attested_semantic,
        )
        result = self._attach_catalogue_visibility(result)
        if self._durable is None or result.version_id is None:
            return result
        status, code = (
            self._linked_version_durability(result.version_id)
            if result.status == "linked"
            else self._retain_versions((result.version_id,))
        )
        return replace(result, durable_authority=status, durable_authority_code=code)

    def _attach_catalogue_visibility(self, result: PublicationResult) -> PublicationResult:
        """Report whether a SHARED catalogue reader can reach this publication.

        `indexed` is claimed ONLY when this database's descriptor was written or
        already matched. An in-memory source has no durable origin and reports
        nothing at all, never a visibility it cannot have. A failure -- and a
        caller's still-open transaction, which this method will not commit on
        their behalf -- reports `unavailable` with a stable code and no path.
        """
        if self._conn.in_transaction:
            return replace(
                result,
                catalogue_visibility="unavailable",
                catalogue_warning=CATALOGUE_ORIGIN_DEFERRED,
            )
        try:
            registration = register_origin(conn=self._conn, artifact_root=self._artifacts.root)
        except OriginRegistrationError:
            return replace(
                result,
                catalogue_visibility="unavailable",
                catalogue_warning=CATALOGUE_ORIGIN_UNAVAILABLE,
            )
        if registration is None:
            return result
        return replace(result, catalogue_visibility="indexed")

    def _register_local(
        self,
        *,
        design_id: str,
        campaign_id: str,
        candidate_id: str,
        now_utc: str,
        metadata: PublicationMetadata | None,
        attested_semantic: SemanticObservation | None,
    ) -> PublicationResult:
        """The one publication path, shared by the public entry point and the
        native mint sink.

        `attested_semantic` is the ONLY inbound verdict anywhere in this module,
        and exactly one production caller supplies it: `mint_publication_sink()`,
        which the native `freeze_and_mint()` calls with the verdict its own
        evaluation produced. It is persisted BEFORE any metadata is validated or
        any pending item is drafted, so a projection that fails on malformed
        metadata still leaves the verdict durable and the retry replays it
        instead of losing it -- the defect this parameter exists to close.
        """
        provenance = self.resolve_provenance(
            design_id=design_id, campaign_id=campaign_id, candidate_id=candidate_id
        )
        timestamp = _require_timestamp(now_utc)
        binding = AuthoredRevisionRepository(self._conn).get(provenance.design_id)
        resolved_metadata = PublicationMetadata() if metadata is None else metadata
        if binding is not None:
            from rtb.strategy_library.authored_revisions import verify_stored_authored_revision

            verify_stored_authored_revision(
                self._conn, binding=binding, artifact_root=self.artifact_root,
                kernel_root=self.kernel_root, durable_authority=self._durable,
            )
            if binding.campaign_id != provenance.campaign_row_id:
                raise PublicationContractError("authored revision campaign does not match")
            if not isinstance(resolved_metadata, PublicationMetadata):
                raise PublicationContractError("metadata must be a PublicationMetadata value")
            for actual, expected in ((resolved_metadata.name, binding.group_name),
                                     (resolved_metadata.strategy_description,
                                      binding.group_description)):
                if actual is not None and actual != expected:
                    raise PublicationContractError("authored revision group metadata conflicts")
            existing_group = self._library.repository.get_strategy(binding.library_strategy_id)
            if existing_group is not None and (
                existing_group.name, existing_group.description, existing_group.created_at_utc
            ) != (binding.group_name, binding.group_description, binding.group_created_at_utc):
                raise PublicationContractError("authored revision group identity conflicts")
            existing_versions = self._library.repository.versions_for_provenance(
                provenance.provenance_sha256
            )
            if any(version.library_strategy_id != binding.library_strategy_id
                   for version in existing_versions):
                raise PublicationContractError("authored revision version group conflicts")
            if existing_versions:
                self._check_existing_metadata(
                    provenance=provenance, version=existing_versions[-1],
                    metadata=resolved_metadata, library_strategy_id=binding.library_strategy_id,
                )
        reuse_link = self._publication.get_evaluation_link(f"reuse-{provenance.design_id}")
        if binding is not None and reuse_link is not None:
            raise PublicationContractError("authored revision cannot be a library reuse")
        if reuse_link is not None:
            return self._link_minted_reuse(
                provenance=provenance,
                preliminary_link=reuse_link,
                observation=attested_semantic,
                timestamp=timestamp,
            )
        if attested_semantic is not None:
            if not isinstance(attested_semantic, SemanticObservation):
                raise PublicationContractError(
                    "the attested semantic observation must be a SemanticObservation value"
                )
            self._record_attestation(
                provenance=provenance,
                observation=attested_semantic,
                recorded_at_utc=timestamp,
            )
        semantic_observation = self._durable_semantic_observation(provenance)
        if not isinstance(resolved_metadata, PublicationMetadata):
            raise PublicationContractError("metadata must be a PublicationMetadata value")
        missing = resolved_metadata.missing_fields()
        library_strategy_id = (self.library_strategy_id(provenance.design_id) if binding is None
                               else binding.library_strategy_id)
        provenance_sha256 = provenance.provenance_sha256
        attested_kinds = () if semantic_observation is None else ("semantic",)
        existing = self._library.repository.versions_for_provenance(provenance_sha256)
        if existing:
            return self._link_existing(
                provenance=provenance,
                version=existing[-1],
                metadata=resolved_metadata,
                semantic_observation=semantic_observation,
                attested_evidence=attested_kinds,
                timestamp=timestamp,
                library_strategy_id=library_strategy_id,
            )
        if missing:
            return self._register_pending(
                provenance=provenance,
                missing=missing,
                timestamp=timestamp,
                attested_evidence=attested_kinds,
                library_strategy_id=library_strategy_id,
            )
        published = self._publish_version(
            provenance=provenance,
            metadata=resolved_metadata,
            library_strategy_id=library_strategy_id,
            timestamp=timestamp,
            binding=binding,
        )
        context = provenance.evidence_context()
        version_id = published.version.version_id
        for observation in self._observations(
            provenance=provenance,
            semantic_observation=semantic_observation,
            timestamp=timestamp,
            design_id=design_id,
            already_observed=self._recorded_check_kinds(version_id),
        ):
            self._record_observation(
                version_id=published.version.version_id,
                provenance=provenance,
                observation=observation,
                context=context,
                recorded_at_utc=timestamp,
            )
        qualification = self.qualification_for_version(published.version.version_id)
        return PublicationResult(
            status="published",
            reason=(
                "library version registered"
                if published.created
                else "library version already registered; this call replayed it"
            ),
            design_id=provenance.design_id,
            campaign_id=provenance.campaign_id,
            candidate_id=provenance.candidate_id,
            library_strategy_id=library_strategy_id,
            provenance_sha256=provenance_sha256,
            authored_source_sha256=provenance.authored_source_sha256,
            version_id=published.version.version_id,
            manifest_sha256=published.version.manifest_sha256,
            created=published.created,
            subject_source_sha256=provenance.instrumented_source_sha256,
            subject_ex5_sha256=provenance.ex5_sha256,
            technical_qualification=qualification,
            attested_evidence=attested_kinds,
        )

    def qualification_for_version(self, version_id: str) -> TechnicalQualification:
        """The current four-check technical projection of one version.

        Read-only, and honest about absence in two different ways: a check with
        no row at all is reported as `missing` with `recorded=False`, while a
        recorded `missing`/`unavailable` row is reported as the observation it
        is. Nothing here upgrades a state or borrows evidence from another
        version.

        THE SMOKE SLOT IS RE-DERIVED FROM THE RUNS' OWN HISTORY, not read out of
        the stored snapshot alone (T3.1 correction). Evidence rows record what was
        true when the publication ran; a smoke run taken AFTERWARDS appends a
        migration-089 claim/observation and does not touch them. Without the
        overlay this projection kept answering `passed` on the strength of an
        older measurement that a newer durable CLAIM had already superseded -- and
        it did so until somebody happened to re-register, which is precisely the
        retry the read is supposed to make unnecessary. The overlay reads rows and
        runs nothing: there is no terminal seam on this path and no argument
        through which a verdict could arrive.
        """
        record = self._library.repository.get_version(version_id)
        if record is None:
            raise PublicationNotFoundError(f"library version {version_id!r} is not registered")
        if record.provenance_sha256 is None:
            raise PublicationContractError(
                f"library version {version_id!r} records no provenance digest, so technical "
                "evidence cannot be matched against it"
            )
        current = self._publication.current_technical_evidence(version_id)
        return qualification_from_evidence(
            version_id=version_id,
            provenance_sha256=record.provenance_sha256,
            current=current,
            smoke_override=self.current_native_smoke_check(
                self._publication, current=current
            ),
        )

    def list_pending_registrations(self) -> tuple[LibraryRegistrationPendingRecord, ...]:
        """Every publication still waiting for user-confirmed metadata."""
        return self._publication.list_pending_registrations()

    def get_pending_registration(
        self, pending_id: str
    ) -> LibraryRegistrationPendingRecord | None:
        """Read one pending item by its identity. `None` on no row."""
        return self._publication.get_pending_registration(pending_id)

    def list_technical_evidence(
        self, version_id: str
    ) -> tuple[LibraryTechnicalEvidenceRecord, ...]:
        """Every observation ever recorded for one version, oldest first."""
        return self._publication.list_technical_evidence(version_id)

    def native_semantic_attestation(
        self, *, design_id: str, campaign_id: str, candidate_id: str
    ) -> LibrarySemanticAttestationRecord | None:
        """The native semantic verdict stored for one authorship, if any.

        Read-only, and the observable form of the durable replay authority: a
        caller can see WHICH observation is stored for this chain and when it
        was made, without any way to overwrite it. `None` means the native mint
        never attested one.
        """
        provenance = self.resolve_provenance(
            design_id=design_id, campaign_id=campaign_id, candidate_id=candidate_id
        )
        return self._publication.native_semantic_attestation(provenance.provenance_sha256)

    def list_native_smoke_receipts(
        self, *, design_id: str, campaign_id: str
    ) -> tuple[LibraryNativeSmokeReceiptRecord, ...]:
        """Every native smoke OBSERVATION recorded for one authorship, old first.

        Read-only, and deliberately NOT keyed on a candidate: the qualifying
        smoke run happens before the mint, so the receipt is bound to the
        authorship and its artifacts, and a caller reads it by those. Whether a
        given receipt describes a given PUBLISHED version is decided on the
        version's own read path, by matching subject digests -- never by the
        fact that a row exists.

        PRE-RUN CLAIMS ARE NOT RETURNED. A claim carries no verdict (`passed` is
        `None`), so handing one to a reader of receipts would present a run that
        has not returned as though it had. The read path that must see both
        phases compares them together, by row order, where a claim means exactly
        what it means: a run whose result is outstanding.
        """
        return self._publication.list_native_smoke_receipts(
            design_id=_require_text(design_id, field="design_id"),
            campaign_id=_require_text(campaign_id, field="campaign_id"),
        )

    def record_native_smoke_evidence(
        self, request: SmokeEvidenceRequest, *, now_utc: str
    ) -> dict[str, object]:
        """Persist ONE PHASE of ONE observed native smoke run and report the outcome.

        THE ONLY PRODUCER OF A SMOKE OBSERVATION, and the wiring is what makes
        that true rather than a docstring: the callable the research session
        hands to `verify_smoke()` is this method, and `verify_smoke()` builds the
        request from the `SmokeReport` its own seam returned plus the digests it
        took on both sides of that call. No MCP tool signature, no API body and
        no argument of this service carries a verdict, a digest or a path, so a
        fabricated smoke PASS has no representation to travel through.

        ONE ENTRY POINT, TWO PHASES, because the composition root wires ONE
        callable: the request carries a `SmokeEvidenceClaim` before the run and a
        `SmokeEvidenceObservation` after it. A second seam would be a second
        thing to remember to install, and the phase nobody installed would be
        the one that keeps a lost result from passing as an older verdict.

        A FAILED RUN IS PERSISTED TOO, and that is the point rather than an
        oversight: without the row, a later reader could not tell "smoke was
        never run" from "smoke ran and failed". Persisting it never qualifies
        anything -- the version's projection maps `passed=False` to `failed`, and
        only `passed` counts.

        A RUN WHOSE RESULT NEVER ARRIVES IS PERSISTED TOO, as its claim, and
        that is the causality half of this method. Without it, a run whose
        persistence failed left the PREVIOUS reading at the head of the durable
        history, and a later reader presented a superseded PASS as the current
        one -- qualifying a version on a measurement it had already replaced.
        The claim states no verdict, so it cannot qualify anything either.

        IDEMPOTENT, AND RETRIABLE WITHOUT THE RUN. A row identity is derived
        from the WHOLE document the row will store -- the run's own identity,
        its subject digests and the moment recorded -- so re-submitting the SAME
        phase of the SAME run converges on the existing row (`created is False`)
        while a genuinely different run takes its own row. Deriving the identity
        from PART of the document while the replay comparison used the whole of
        it was the defect this replaces: a retry was answered with a conflict,
        and the run's real result never became durable. Nothing here runs a
        backtest: a retry after a partial failure re-persists the SAME
        observation, which is why the retry path costs no terminal time.
        """
        if not isinstance(request, SmokeEvidenceRequest):
            raise PublicationContractError(
                "a native smoke observation must arrive as a SmokeEvidenceRequest value"
            )
        timestamp = _require_timestamp(now_utc)
        run_identity = _require_run_identity(request.run_identity)
        evidence = request.evidence
        if isinstance(evidence, SmokeEvidenceClaim):
            return self._record_native_smoke_claim(
                request=request,
                claim=evidence,
                run_identity=run_identity,
                timestamp=timestamp,
            )
        if isinstance(evidence, SmokeEvidenceObservation):
            return self._record_native_smoke_observation(
                request=request,
                observation=evidence,
                run_identity=run_identity,
                timestamp=timestamp,
            )
        raise PublicationContractError(
            "a native smoke request must carry either the run's pre-run claim or its "
            f"observed result, not {type(evidence).__name__}"
        )

    def _record_native_smoke_observation(
        self,
        *,
        request: SmokeEvidenceRequest,
        observation: SmokeEvidenceObservation,
        run_identity: str,
        timestamp: str,
    ) -> dict[str, object]:
        """Persist the run's observed result under the identity it was minted with."""
        record = NativeSmokeObservation(
            design_id=_require_text(request.design_id, field="design_id"),
            campaign_id=_require_text(request.campaign_id, field="campaign_id"),
            strategy_id=_require_text(request.strategy_id, field="strategy_id"),
            run_identity=run_identity,
            passed=observation.passed,
            trades=observation.trades,
            observed_at_utc=timestamp,
            subject_source_sha256=observation.subject_source_sha256,
            subject_ex5_sha256=observation.subject_ex5_sha256,
            receipt_source_sha256=observation.receipt_source_sha256,
            receipt_ex5_sha256=observation.receipt_ex5_sha256,
            symbol=_require_text(observation.symbol, field="symbol"),
            timeframe=_require_text(observation.timeframe, field="timeframe"),
            kernel_version=_require_text(observation.kernel_version, field="kernel_version"),
            generation_attempt_id=observation.generation_attempt_id,
        )
        document = record.to_document()
        registered = self._publication.register_native_smoke_receipt(
            smoke_receipt_id=_smoke_row_id("smoke", document),
            run_identity=run_identity,
            design_id=record.design_id,
            campaign_row_id=request.campaign_row_id,
            campaign_id=record.campaign_id,
            strategy_id=record.strategy_id,
            generation_attempt_id=record.generation_attempt_id,
            subject_source_sha256=record.subject_source_sha256,
            subject_ex5_sha256=record.subject_ex5_sha256,
            receipt_source_sha256=record.receipt_source_sha256,
            receipt_ex5_sha256=record.receipt_ex5_sha256,
            passed=record.passed,
            trades=record.trades,
            receipt=document,
            observed_at_utc=record.observed_at_utc,
            recorded_at_utc=timestamp,
        )
        payload = {
            "status": "recorded",
            "phase": "observed",
            "smoke_receipt_id": registered.receipt.smoke_receipt_id,
            "run_identity": registered.receipt.run_identity,
            "passed": registered.receipt.passed,
            "trades": registered.receipt.trades,
            "created": registered.created,
            "observed_at_utc": registered.receipt.observed_at_utc,
        }
        # Best-effort: the CLAIM before this run was held or retained, so a failure
        # here leaves the durable view conservative (never the older PASS).
        return self._with_durability(
            payload, self._subject_versions(record.design_id, record.campaign_id))

    # -- durable retention (T4b1b) -------------------------------------------

    def _subject_versions(self, design_id: str, campaign_id: str) -> tuple[str, ...]:
        """The versions a native smoke row of this subject can change (none if no authority)."""
        if self._durable is None:
            return ()
        return self._publication.versions_bound_to_subject(
            design_id=design_id, campaign_id=campaign_id)

    def _exported(self, version_id: str) -> bool:
        """Whether the durable authority already holds a commit of this version.

        Read from the authority's own exclusive commit names (T4a): only an
        exported version can present an older durable PASS that a new origin
        row could supersede.
        """
        from rtb.strategy_library.authority import _commit_name

        return _commit_name(version_id, 1) in self._durable._commits.names()

    def _hold_exported(self, versions, *, purpose: str, rows, design_id: str,
                       timestamp: str) -> None:
        """Recover stranded holds, then hold the exact `rows` for EVERY bound version.

        Runs BEFORE the origin write. Recovery replays, from its signed record,
        each pending intent of this purpose and design whose exact row is absent
        from the origin (an origin write that never happened), so the ordinary
        retry path completes it instead of leaving reuse blocked forever.

        A version not yet exported is exported first (its CURRENT rows, before
        this write) and then held too: a one-time "not exported" answer cannot
        protect the write, because another session may export the older PASS
        between that answer and the write (T4b1b B1). If the first export fails
        and the version is still unexported, the write is refused, never left
        unheld. The intent is keyed by the exact rows, so a replay of the same
        operation is a no-op. Any failure raises before the mutation and the
        caller refuses it.
        """
        if self._durable is None:
            return
        from rtb.strategy_library.authority import DurableAuthorityError, RequiredOriginRow

        exported = tuple(version for version in versions if self._exported(version))
        for version in exported:
            self._recover_stranded(version, purpose=purpose, design_id=design_id,
                                   timestamp=timestamp)
        if not rows:
            return
        for version in versions:
            if version in exported:
                continue
            try:
                self._durable.retain(self._conn, version_id=version,
                                     workspace_root=self._workspace_root,
                                     kernel_root=self._kernel_root)
            except (DurableAuthorityError, OSError) as exc:
                if not self._exported(version):  # nobody exported it meanwhile either
                    raise DurableAuthorityError(
                        f"version {version!r} cannot be exported before an update that may "
                        f"lower its qualification ({type(exc).__name__}); the update was "
                        "refused and nothing was written") from exc
        exported = tuple(versions)
        required = tuple(RequiredOriginRow(row.table, row.intent_match()) for row in rows)
        # The key is the exact rows' own ids, so the same operation replays its intent.
        row_ids = sorted(
            row.values["evidence_id" if row.table == "technical_evidence" else "smoke_receipt_id"]
            for row in rows)
        key = f"{purpose}-" + sha256_hex("|".join(row_ids).encode())[:40]
        for version in exported:
            self._durable.begin_intent(
                version_id=version, intent_key=key, purpose=purpose, required=required)

    def _recover_stranded(self, version_id: str, *, purpose: str, design_id: str,
                          timestamp: str) -> None:
        """Replay the exact rows of this version's pending holds that the origin lacks."""
        view = self._durable.load(version_id, allow_pending=True)
        for intent in view.pending_intents:
            if intent.purpose != purpose:
                continue
            for required in intent.required:
                if required.match.get("design_id") != design_id:
                    continue
                row = prepared_row_from_values(
                    required.table, required.match, recorded_at_utc=timestamp)
                if row.table == "technical_evidence":
                    self._publication.register_prepared_technical_evidence(row)
                else:
                    self._publication.register_prepared_native_smoke_row(row)

    def _with_durability(self, payload: dict[str, object], versions) -> dict[str, object]:
        """Add the durable status to a smoke payload when a version is involved."""
        if not versions:
            return payload
        status, code = self._retain_versions(versions)
        payload["durable_authority"] = status
        if code is not None:
            payload["durable_authority_code"] = code
        return payload

    def _linked_version_durability(self, version_id: str) -> tuple[str, str | None]:
        """Verify source retention without exporting a target RUN as the author.

        Reuse links and target semantic attestations belong to this RUN. They
        cannot refresh the original version's signed identity or qualification.
        Use the same verified source selection as preview, including its refusal
        of imported identity conflicts, unavailable proof and pending updates.
        Same-origin reuse still retains this database's OWN native version history.
        """
        from rtb.strategy_library.authority import DurableVersionPendingError
        from rtb.strategy_library.source_resolution import (
            SourceResolutionRefusedError,
            resolve_version_source,
        )

        if self._conn.in_transaction:
            status = "pending" if self._pending(version_id) else "deferred"
            return status, DURABLE_RETENTION_DEFERRED
        try:
            source = resolve_version_source(
                self._conn, version_id, repository=self._library.repository,
                publication=self._publication, durable=self._durable)
        except SourceResolutionRefusedError as exc:
            if isinstance(exc.__cause__, DurableVersionPendingError):
                return "pending", DURABLE_UPDATE_PENDING
            return "unavailable", DURABLE_AUTHORITY_UNAVAILABLE
        except OSError:
            return "unavailable", DURABLE_AUTHORITY_UNAVAILABLE
        if source is not None and source.origin == "durable":
            return "retained", None
        if source is not None and source.evidence:
            return self._retain_versions((version_id,))
        return "unavailable", DURABLE_AUTHORITY_UNAVAILABLE

    def _retain_versions(self, versions) -> tuple[str, str | None]:
        """Retain each version's committed rows; report the least favourable outcome.

        Never commits or rolls back a caller's transaction: with one open, nothing
        uncommitted is exported and retention is deferred. Durability faults
        (authority or OS errors) are reported, never raised, because the local
        rows are already committed; a still-unresolved hold reports `pending`.
        """
        from rtb.strategy_library.authority import DurableAuthorityError

        if self._conn.in_transaction:
            if any(self._pending(version) for version in versions):
                return "pending", DURABLE_RETENTION_DEFERRED
            return "deferred", DURABLE_RETENTION_DEFERRED
        failed = False
        for version in versions:
            try:
                self._durable.retain(self._conn, version_id=version,
                                     workspace_root=self._workspace_root,
                                     kernel_root=self._kernel_root)
            except (DurableAuthorityError, OSError):
                failed = True
        if any(self._pending(version) for version in versions):
            return "pending", DURABLE_UPDATE_PENDING
        if failed:
            return "unavailable", DURABLE_AUTHORITY_UNAVAILABLE
        return "retained", None

    def _pending(self, version_id: str) -> bool:
        """Whether an unresolved signed hold still blocks this version's durable reuse."""
        from rtb.strategy_library.authority import DurableAuthorityError

        try:
            if not self._exported(version_id):
                return False
            return bool(self._durable.load(version_id, allow_pending=True).pending_intents)
        except (DurableAuthorityError, OSError, StorageError):
            return True  # unreadable state cannot be shown to be unblocked

    def _record_native_smoke_claim(
        self,
        *,
        request: SmokeEvidenceRequest,
        claim: SmokeEvidenceClaim,
        run_identity: str,
        timestamp: str,
    ) -> dict[str, object]:
        """Persist the run's pre-run claim, so a lost result cannot pass as an older one.

        The claim is written BEFORE the run executes and is the durable half of
        the fail-closed rule: if the observation never arrives, the newest row
        for these artifacts is a claim with no verdict, and a reader reports the
        check as unqualified instead of presenting the previous reading as the
        current one.
        """
        record = NativeSmokeClaim(
            design_id=_require_text(request.design_id, field="design_id"),
            campaign_id=_require_text(request.campaign_id, field="campaign_id"),
            strategy_id=_require_text(request.strategy_id, field="strategy_id"),
            run_identity=run_identity,
            observed_at_utc=timestamp,
            subject_source_sha256=claim.subject_source_sha256,
            subject_ex5_sha256=claim.subject_ex5_sha256,
            receipt_source_sha256=claim.receipt_source_sha256,
            receipt_ex5_sha256=claim.receipt_ex5_sha256,
            symbol=_require_text(claim.symbol, field="symbol"),
            timeframe=_require_text(claim.timeframe, field="timeframe"),
            kernel_version=_require_text(claim.kernel_version, field="kernel_version"),
            generation_attempt_id=claim.generation_attempt_id,
        )
        document = record.to_document()
        prepared = prepare_native_smoke_claim_row(
            smoke_receipt_id=_smoke_row_id("claim", document),
            run_identity=run_identity,
            design_id=record.design_id,
            campaign_row_id=request.campaign_row_id,
            campaign_id=record.campaign_id,
            strategy_id=record.strategy_id,
            generation_attempt_id=record.generation_attempt_id,
            subject_source_sha256=record.subject_source_sha256,
            subject_ex5_sha256=record.subject_ex5_sha256,
            receipt_source_sha256=record.receipt_source_sha256,
            receipt_ex5_sha256=record.receipt_ex5_sha256,
            claim=document,
            observed_at_utc=record.observed_at_utc,
            recorded_at_utc=timestamp,
        )
        versions = self._subject_versions(record.design_id, record.campaign_id)
        # A CLAIM supersedes an older reading of every version of this subject, so
        # an EXPORTED one is held before the claim is written (T4b1b, E1-B). A
        # failure here raises, the claim is not recorded, and the run is refused.
        self._hold_exported(
            versions,
            purpose="native_smoke_claim",
            rows=(
                ()
                if self._publication.get_native_smoke_receipt(
                    prepared.values["smoke_receipt_id"]) is not None
                else (prepared,)
            ),
            design_id=record.design_id,
            timestamp=timestamp,
        )
        registered = self._publication.register_prepared_native_smoke_row(prepared)
        payload = {
            "status": "recorded",
            "phase": "claimed",
            "smoke_receipt_id": registered.receipt.smoke_receipt_id,
            "run_identity": registered.receipt.run_identity,
            "created": registered.created,
            "observed_at_utc": registered.receipt.observed_at_utc,
        }
        return self._with_durability(payload, versions)

    @staticmethod
    def library_strategy_id(design_id: str) -> str:
        """The stable library identity of a design: `strategy-<design_id>`.

        DERIVED, never supplied. A caller-chosen library id would let two
        spellings of one design become two library strategies, and the version
        identity (`v-<chain digest>`) is already derived from the chain, so a
        caller-chosen id would break neither deduplication nor provenance --
        it would only make the grouping unreproducible.
        """
        return f"strategy-{_require_text(design_id, field='design_id')}"

    def mint_publication_sink(
        self, *, metadata: PublicationMetadata | None = None
    ):
        """Build the sink `freeze_and_mint()` may call after a successful mint.

        The returned callable takes one `MintPublicationRequest` and returns the
        JSON-safe publication payload, so `freeze_and_mint` embeds a caller's
        publication outcome without importing this package. It performs no
        research: the sink only records what the mint already established.

        IT IS THE ONLY PRODUCER OF A SEMANTIC VERDICT, and the wiring is what
        makes that true rather than a docstring: the composition root hands this
        callable to `freeze_and_mint()`, which invokes it with the verdict its
        OWN evaluation produced. The MCP/HTTP surfaces have no path to it (no
        tool accepts an observation), so the only way a semantic PASS can exist
        for a chain is that the native mint observed one and this sink persisted
        it before anything else could fail.
        """

        def _sink(request: MintPublicationRequest) -> dict[str, object]:
            semantic = request.semantic
            result = self._register(
                design_id=request.design_id,
                campaign_id=request.campaign_id,
                candidate_id=request.candidate_id,
                now_utc=request.now_utc,
                metadata=metadata,
                attested_semantic=SemanticObservation(
                    outcome=semantic.outcome,
                    records_observed=semantic.records_observed,
                    evidence_floor_cleared=semantic.cleared_evidence_floor,
                    observed_at_utc=request.now_utc,
                    example_verdicts=semantic.example_verdicts,
                ),
            )
            return result.to_payload()

        return _sink

    # -- publication internals --------------------------------------------

    def _link_minted_reuse(
        self,
        *,
        provenance: NativeAuthorshipProvenance,
        preliminary_link,
        observation: SemanticObservation | None,
        timestamp: str,
    ) -> PublicationResult:
        """Append the candidate-bound completion of a pre-mint reuse link.

        The materialization link remains immutable and candidate-less. This
        separate deterministic identity records the successful native mint,
        after re-resolving the exact target artifacts and candidate ownership.
        Both writes are one transaction: a failed append cannot leave only the
        target semantic attestation behind, or vice versa.
        """
        if (
            preliminary_link.design_id != provenance.design_id
            or preliminary_link.campaign_id != provenance.campaign_row_id
            or preliminary_link.candidate_id is not None
            or (preliminary_link.symbol, preliminary_link.timeframe)
            != (provenance.symbol, provenance.timeframe)
        ):
            raise ProvenanceMismatchError(
                "the pre-mint reuse link does not name this target design and campaign, or is "
                "already bound to another candidate"
            )
        version = self._publication.get_version(preliminary_link.version_id)
        if version is None or version.manifest_sha256 != preliminary_link.manifest_sha256:
            raise ProvenanceMismatchError(
                "the pre-mint reuse link does not resolve to its exact immutable version manifest"
            )
        if provenance.authored_source_sha256 != version.source_sha256:
            raise ProvenanceMismatchError(
                "the target's authenticated authored source differs from the "
                "selected library version"
            )
        self._library.recover_version_source(version.version_id)
        try:
            effective_inputs = json.loads(preliminary_link.effective_inputs_json)
        except (TypeError, ValueError) as exc:
            raise ProvenanceMismatchError(
                "the pre-mint reuse link's effective inputs cannot be authenticated"
            ) from exc
        if not isinstance(effective_inputs, Mapping):
            raise ProvenanceMismatchError(
                "the pre-mint reuse link's effective inputs are not an object"
            )
        linked_id = f"reuse-{provenance.design_id}-candidate-{provenance.candidate_id}"
        with transaction(self._conn):
            if observation is not None:
                if not isinstance(observation, SemanticObservation):
                    raise PublicationContractError(
                        "the attested semantic observation must be a SemanticObservation value"
                    )
                prior = self._publication.native_semantic_attestation(
                    provenance.provenance_sha256
                )
                if prior is None:
                    self._record_attestation(
                        provenance=provenance,
                        observation=observation,
                        recorded_at_utc=timestamp,
                    )
                else:
                    try:
                        durable = SemanticObservation.from_document(prior.document)
                    except PublicationContractError as exc:
                        raise ProvenanceMismatchError(
                            "the target's persisted native semantic observation is unusable"
                        ) from exc
                    if _semantic_observation_content(durable) != _semantic_observation_content(
                        observation
                    ):
                        raise ProvenanceMismatchError(
                            "the retried native mint semantic observation disagrees with the "
                            "target's immutable persisted observation"
                        )
            registered = self._library.repository.register_evaluation_link(
                evaluation_link_id=linked_id,
                version_id=version.version_id,
                effective_inputs=effective_inputs,
                created_at_utc=timestamp,
                campaign_id=provenance.campaign_row_id,
                design_id=provenance.design_id,
                candidate_id=provenance.candidate_row_id,
                symbol=provenance.symbol,
                timeframe=provenance.timeframe,
                native_result_reference=preliminary_link.native_result_reference,
            )
        semantic = self._durable_semantic_observation(provenance)
        return PublicationResult(
            status="linked",
            reason="native mint linked the reused version to its exact target candidate",
            design_id=provenance.design_id,
            campaign_id=provenance.campaign_id,
            candidate_id=provenance.candidate_id,
            library_strategy_id=version.library_strategy_id,
            provenance_sha256=provenance.provenance_sha256,
            authored_source_sha256=provenance.authored_source_sha256,
            version_id=version.version_id,
            manifest_sha256=version.manifest_sha256,
            created=registered.created,
            subject_source_sha256=provenance.instrumented_source_sha256,
            subject_ex5_sha256=provenance.ex5_sha256,
            attested_evidence=("semantic",) if semantic is not None else (),
            evaluation_link_id=linked_id,
        )

    def _record_attestation(
        self,
        *,
        provenance: NativeAuthorshipProvenance,
        observation: SemanticObservation,
        recorded_at_utc: str,
    ) -> None:
        """Persist the native mint's own semantic verdict BEFORE anything else.

        This is the durable replay authority. It runs before the metadata check
        and before any pending item is drafted, because the failure it exists
        for is a projection that dies on malformed metadata: without this write
        the verdict would be lost with the process, and the retry -- which must
        never re-mint -- could only report `missing`.

        `observed_at_utc` is validated here rather than trusted: the row's
        timestamp column is structurally bound to the document, so a value the
        schema would refuse must fail at the argument instead.
        """
        _require_timestamp(observation.observed_at_utc)
        self._publication.register_native_semantic_attestation(
            provenance_sha256=provenance.provenance_sha256,
            design_id=provenance.design_id,
            campaign_id=provenance.campaign_id,
            candidate_id=provenance.candidate_id,
            attestation=observation.to_document(),
            observed_at_utc=observation.observed_at_utc,
            recorded_at_utc=recorded_at_utc,
        )

    def _durable_semantic_observation(
        self, provenance: NativeAuthorshipProvenance
    ) -> SemanticObservation | None:
        """The native semantic verdict stored for this chain, if one is.

        Read-only. `None` means no native mint ever attested one -- which is a
        truthful absence, not a license to infer a PASS from the mint status.
        """
        record = self._publication.native_semantic_attestation(provenance.provenance_sha256)
        if record is None:
            return None
        try:
            return SemanticObservation.from_document(record.document)
        except PublicationContractError as exc:
            raise ProvenanceMismatchError(
                f"the stored native semantic attestation for provenance "
                f"{provenance.provenance_sha256!r} is not a usable observation: {exc}"
            ) from exc

    def _register_pending(
        self,
        *,
        provenance: NativeAuthorshipProvenance,
        missing: tuple[str, ...],
        timestamp: str,
        attested_evidence: tuple[str, ...],
        library_strategy_id: str,
    ) -> PublicationResult:
        provenance_sha256 = provenance.provenance_sha256
        registered = self._publication.register_pending_registration(
            pending_id=f"pending-{provenance_sha256[:24]}",
            library_strategy_id=library_strategy_id,
            design_id=provenance.design_id,
            campaign_id=provenance.campaign_id,
            candidate_id=provenance.candidate_id,
            provenance_sha256=provenance_sha256,
            authored_source_sha256=provenance.authored_source_sha256,
            missing_metadata=missing,
            reason=(
                "user-confirmed publication metadata is incomplete: "
                + ", ".join(missing)
            ),
            created_at_utc=timestamp,
        )
        attested_kinds = tuple(sorted(set(attested_evidence), key=_kind_order))
        return PublicationResult(
            status="registration_pending",
            reason=registered.pending.reason,
            design_id=provenance.design_id,
            campaign_id=provenance.campaign_id,
            candidate_id=provenance.candidate_id,
            library_strategy_id=library_strategy_id,
            provenance_sha256=provenance_sha256,
            authored_source_sha256=provenance.authored_source_sha256,
            version_id=None,
            manifest_sha256=None,
            created=registered.created,
            subject_source_sha256=provenance.instrumented_source_sha256,
            subject_ex5_sha256=provenance.ex5_sha256,
            pending_id=registered.pending.pending_id,
            missing_metadata=missing,
            technical_qualification=None,
            attested_evidence=attested_kinds,
        )

    def _link_existing(
        self,
        *,
        provenance: NativeAuthorshipProvenance,
        version,
        metadata: PublicationMetadata,
        semantic_observation: SemanticObservation | None,
        attested_evidence: tuple[str, ...],
        timestamp: str,
        library_strategy_id: str,
    ) -> PublicationResult:
        """Link a completion call to the version this authorship already has.

        ONE VERSION PER PROVENANCE CHAIN is structural rather than a convention:
        `version_id` is derived from the chain digest, so a second row for the
        same authorship is impossible and every later call -- the retry after a
        failed projection, or the call that follows a native smoke run -- lands
        on this exact version instead of publishing a duplicate.

        Metadata is NOT required here. The human name, descriptions and
        supported-input contract were confirmed at first publication; that
        version is the one they were confirmed for, so requiring a completion
        call to restate them would only add a way to get them wrong. If a caller
        DOES supply complete metadata, it must reproduce the pinned manifest
        exactly -- a different one is refused, never applied.
        """
        self._check_existing_metadata(
            provenance=provenance, version=version, metadata=metadata,
            library_strategy_id=library_strategy_id,
        )
        context = provenance.evidence_context()
        prepared = tuple(
            self._prepare_observation(
                version_id=version.version_id,
                provenance=provenance,
                observation=observation,
                context=context,
                recorded_at_utc=timestamp,
            )
            for observation in self._observations(
                provenance=provenance,
                semantic_observation=semantic_observation,
                timestamp=timestamp,
                design_id=provenance.design_id,
                already_observed=self._recorded_check_kinds(version.version_id),
            )
        )
        # A refresh re-runs static and re-derives smoke, so it can LOWER the
        # qualification of an exported version: hold it first (T4b1b, E2-B).
        self._hold_exported(
            (version.version_id,),
            purpose="publication_refresh",
            rows=tuple(
                row for row in prepared
                if self._publication.get_technical_evidence(row.values["evidence_id"]) is None
            ),
            design_id=provenance.design_id,
            timestamp=timestamp,
        )
        for row in prepared:
            self._publication.register_prepared_technical_evidence(row)
        return PublicationResult(
            status="published",
            reason="library version already registered; this call linked to it",
            design_id=provenance.design_id,
            campaign_id=provenance.campaign_id,
            candidate_id=provenance.candidate_id,
            library_strategy_id=library_strategy_id,
            provenance_sha256=provenance.provenance_sha256,
            authored_source_sha256=provenance.authored_source_sha256,
            version_id=version.version_id,
            manifest_sha256=version.manifest_sha256,
            created=False,
            subject_source_sha256=provenance.instrumented_source_sha256,
            subject_ex5_sha256=provenance.ex5_sha256,
            technical_qualification=self.qualification_for_version(version.version_id),
        )

    def _check_existing_metadata(self, *, provenance, version, metadata, library_strategy_id):
        """Refuse a complete retry that changes the already published manifest."""
        if metadata.is_complete():
            candidate_manifest = self._manifest_for(
                provenance=provenance,
                metadata=metadata,
                library_strategy_id=library_strategy_id,
            )
            candidate_sha256 = version_manifest_payload(candidate_manifest).manifest_sha256
            if candidate_sha256 != version.manifest_sha256:
                raise StrategyLibraryConflictError(
                    f"authorship {provenance.design_id!r} is already published as version "
                    f"{version.version_id!r} with manifest {version.manifest_sha256}; the "
                    "supplied metadata would redefine an immutable version, which is refused "
                    "-- a changed description or supported-input contract needs its own "
                    "version, and a change to the algorithm or its dependencies needs a new "
                    "authorship"
                )

    def _manifest_for(
        self,
        *,
        provenance: NativeAuthorshipProvenance,
        metadata: PublicationMetadata,
        library_strategy_id: str,
    ):
        """Build the normalized manifest one publication payload implies.

        Used by BOTH the publish path and the link path's comparison, so a
        completion call is checked against exactly the manifest a first
        publication would have written.
        """
        design = self._design(provenance.design_id)
        supported_inputs = metadata.supported_inputs or ()
        self._require_exposed_inputs(
            supported_inputs, design=design, design_id=provenance.design_id
        )
        binding = AuthoredRevisionRepository(self._conn).get(provenance.design_id)
        return build_version_manifest(
            library_strategy_id=library_strategy_id,
            version_id=f"v-{provenance.provenance_sha256[:32]}",
            description=str(metadata.version_description),
            source_sha256=provenance.authored_source_sha256,
            dependencies=LibraryDependencyManifest(
                kernel_version=provenance.kernel_version,
                dependencies=provenance.kernel_files,
            ),
            supported_inputs=supported_inputs,
            provenance_sha256=provenance.provenance_sha256,
            authored_revision_sha256=(
                None if binding is None else authored_revision_sha256(binding)
            ),
        )

    def _publish_version(
        self,
        *,
        provenance: NativeAuthorshipProvenance,
        metadata: PublicationMetadata,
        library_strategy_id: str,
        timestamp: str,
        binding=None,
    ):
        manifest = self._manifest_for(
            provenance=provenance,
            metadata=metadata,
            library_strategy_id=library_strategy_id,
        )
        with (nullcontext() if binding is None else transaction(self._conn)):
            group = self._library.repository.register_strategy(
                library_strategy_id=library_strategy_id,
                name=str(metadata.name),
                description=str(metadata.strategy_description),
                created_at_utc=timestamp if binding is None else binding.group_created_at_utc,
            ).strategy
            if binding is not None and group.created_at_utc != binding.group_created_at_utc:
                raise PublicationContractError("authored revision group identity conflicts")
            return self._library.publish_version(
                manifest=manifest,
                source_bytes=provenance.authored_source_bytes,
                registration_request_id=f"req-{provenance.provenance_sha256[:24]}",
                created_at_utc=timestamp,
            )

    def _recorded_check_kinds(self, version_id: str) -> frozenset[str]:
        """The check kinds that already have an evidence row on this version."""
        return frozenset(
            record.check_kind for record in self._publication.list_technical_evidence(version_id)
        )

    def _observations(
        self,
        *,
        provenance: NativeAuthorshipProvenance,
        semantic_observation: SemanticObservation | None,
        timestamp: str,
        design_id: str,
        already_observed: frozenset[str] = frozenset(),
    ) -> tuple[TechnicalEvidenceObservation, ...]:
        """Every check a publication records, drawn from AUTHORITY only.

        - `compile` -- the fresh matching compile receipt the chain already had
          to match before any of this ran;
        - `static`  -- a pure re-run over exactly the retained authored bytes;
        - `semantic` -- the DURABLE native mint attestation, replayed from
          storage (this method is handed what was stored, never a restatement);
        - `smoke`   -- the subject-bound native receipt the run itself wrote, or
          the candidate's own native lifecycle record as HISTORICAL CONTEXT
          when no receipt exists. See `_native_smoke_observation()`.

        WHEN A SOURCE HAS NOTHING TO SAY, THE ABSENCE IS RECORDED HONESTLY and
        the version stays non-eligible. There is deliberately no path from a
        caller to any of these four states: no argument of this service or of
        the MCP tool carries a verdict, so a fabricated qualification has no
        representation to travel through.

        AN ABSENCE PLACEHOLDER NEVER SUPERSEDES A RECORDED OBSERVATION, and
        `already_observed` is what carries that rule. Evidence is a history and
        the highest-rowid row is the version's CURRENT state, so a placeholder
        written later is not a weaker reading of the same fact -- it erases the
        earlier one. The `semantic` verdict is observed once, at the mint
        boundary, while a later completion call has no new observation to add,
        so re-asserting `missing` there would make every completion call
        silently disqualify the version it was completing. Hence: a synthesized
        absence is recorded only while nothing has been observed for that check
        kind.
        """
        compile_basis = (
            "selected generation seed and code authority match the current baked LIMIT source, "
            "compiled binary and minted code digest"
            if _requires_limit_verification(self._design(design_id))
            else "fresh compile receipt matches the current instrumented source and "
            "compiled binary, and the minted code digest matches that binary"
        )
        observations = [
            TechnicalEvidenceObservation(
                check_kind="compile",
                state="passed",
                observed_at_utc=timestamp,
                subject_source_sha256=provenance.instrumented_source_sha256,
                subject_ex5_sha256=provenance.ex5_sha256,
                detail=CheckDetail(basis=compile_basis),
            ),
            self._static_observation(
                provenance=provenance, timestamp=timestamp, design_id=design_id
            ),
        ]
        if semantic_observation is None:
            if "semantic" not in already_observed:
                observations.append(
                    TechnicalEvidenceObservation(
                        check_kind="semantic",
                        state="missing",
                        observed_at_utc=timestamp,
                        detail=CheckDetail(
                            reason=(
                                "no native semantic attestation is stored for this provenance "
                                "chain; a native mint does not gate on the semantic evaluation "
                                "and a caller-declared verdict is never evidence"
                            )
                        ),
                    )
                )
        else:
            details = semantic_observation.to_detail()
            observations.append(
                TechnicalEvidenceObservation(
                    check_kind="semantic",
                    state=(
                        "passed"
                        if semantic_observation.outcome == "VERIFIED"
                        and semantic_observation.evidence_floor_cleared
                        else "failed"
                    ),
                    observed_at_utc=semantic_observation.observed_at_utc,
                    subject_source_sha256=provenance.instrumented_source_sha256,
                    subject_ex5_sha256=provenance.ex5_sha256,
                    detail=details,
                )
            )
        smoke = self._native_smoke_observation(provenance=provenance, timestamp=timestamp)
        if smoke is not None:
            observations.append(smoke)
        elif "smoke" not in already_observed:
            observations.append(
                TechnicalEvidenceObservation(
                    check_kind="smoke",
                    state="missing",
                    observed_at_utc=timestamp,
                    detail=CheckDetail(
                        reason=(
                            "no native smoke row exists for this chain -- neither an "
                            "observation nor a claim naming its artifacts; a candidate "
                            "state transition carries no source or binary digest, the native "
                            "mint does not gate on smoke, and a caller-declared verdict is "
                            "never evidence -- run_smoke records both when it is authorized "
                            "to run again"
                        )
                    ),
                )
            )
        return tuple(sorted(observations, key=lambda item: _kind_order(item.check_kind)))

    def _native_smoke_observation(
        self, *, provenance: NativeAuthorshipProvenance, timestamp: str
    ) -> TechnicalEvidenceObservation | None:
        """Resolve smoke from the DURABLE rows the RUNS THEMSELVES wrote, or not at all.

        THE ORDER MATTERS, AND IT IS THE WHOLE SOUNDNESS OF THIS CHECK.

        1. A migration-089 native smoke row for this authorship is real
           evidence: it was written by `verify_smoke()`, from the `SmokeReport`
           its own injected seam returned, with the authored source, the compiled
           binary and the fresh compile receipt hashed on BOTH sides of the run.
           It is the only source that can say "this binary, built from this
           source, produced this result" -- and the CLAIM it writes before that
           run is the only source that can say "a run over these artifacts
           happened and its result is not durable".

        2. The candidate's own `transition_log` row is NOT evidence and is used
           only when no smoke row exists at all. `record_smoke_result()` derives
           its verdict from a real parsed `BacktestReport`, but it is not the
           only writer of `SMOKE_TEST_PASSED`: `rtb.campaign.machine.transition()`
           is public and refuses only the write-once targets (OOS, the three
           robustness gates, `OPTIMIZED`, `APPROVED_FOR_DEMO`), and
           `TransitionLogRepository.append()` writes the same rows directly. The
           row carries `(from_state, to_state, reason, occurred_at_utc)` and no
           digest of anything, so it can never be bound to the artifacts a
           version pins. It is retained as HISTORICAL CONTEXT and reported
           `unavailable` -- a truthful statement that a lifecycle record exists
           and qualifies nothing.

        WHAT DECIDES BETWEEN ROWS. Rows are a HISTORY appended in causal order,
        so the NEWEST row about THIS version's exact artifact pair decides --
        and a claim at that position is an UNQUALIFIED reading, never a fallback
        to an earlier verdict. A newer observation that does not describe this
        chain is reported `stale` rather than replacing a matching one, because
        the artifact may have been rebuilt back to the very bytes an earlier run
        observed. `stale`, `failed` and the unpersisted-run reading are different
        truthful statements and all are non-qualifying; only `passed` counts.

        `passed` CANNOT BE PRODUCED BY ANYTHING BUT AN OBSERVATION. Neither this
        method nor any caller can invent one, and an observation that failed
        stays `failed` forever rather than being re-read as a pass.
        """
        rows = self._publication.list_native_smoke_rows(
            design_id=provenance.design_id, campaign_id=provenance.campaign_id
        )
        if rows:
            reading = self._smoke_rows_reading(provenance=provenance, rows=rows)
            if reading is not None:
                return reading
        return self._lifecycle_smoke_context(provenance=provenance, timestamp=timestamp)

    @staticmethod
    def _smoke_observation_reading(
        *,
        provenance: NativeAuthorshipProvenance | _SmokeSubject,
        observations: list[NativeSmokeObservation],
    ) -> TechnicalEvidenceObservation:
        """Read the newest DESCRIBABLE observation out of an ordered candidate list.

        The newest observation decides; when it cannot describe this chain -- a
        borrowed generation lineage, another symbol or kernel -- the scan walks
        back for one that does, because the artifact may have been rebuilt back
        to the very bytes an earlier run observed. When nothing describes it, the
        newest one is reported `stale` with the reasons it does not.
        """
        selected = observations[-1]
        mismatches: tuple[tuple[str, str, str], ...] = (
            StrategyLibraryPublicationService._smoke_subject_mismatches(
                provenance=provenance, observation=selected
            )
        )
        if mismatches:
            for observation in reversed(observations):
                candidate = StrategyLibraryPublicationService._smoke_subject_mismatches(
                    provenance=provenance, observation=observation
                )
                if not candidate:
                    selected, mismatches = observation, candidate
                    break
        detail = selected.to_detail()
        state = "stale" if mismatches else ("passed" if selected.passed else "failed")
        return TechnicalEvidenceObservation(
            check_kind="smoke",
            state=state,
            observed_at_utc=selected.observed_at_utc,
            subject_source_sha256=selected.subject_source_sha256,
            subject_ex5_sha256=selected.subject_ex5_sha256,
            detail=CheckDetail(
                basis=detail.basis,
                passed=selected.passed,
                trades=selected.trades,
                reason=(
                    None
                    if not mismatches
                    else (
                        "the recorded native smoke observation does not describe this "
                        "version: "
                        + "; ".join(
                            f"{field} expected {expected!r} observed {observed!r}"
                            for field, expected, observed in mismatches
                        )
                    )
                ),
                subject_mismatch=mismatches,
            ),
        )

    @staticmethod
    @staticmethod
    def _unpersisted_smoke_run_observation(
        *, claim: NativeSmokeClaim
    ) -> TechnicalEvidenceObservation:
        """The reading of a run whose claim is durable and whose result is NOT.

        Fail-closed by construction: the check is `unavailable` -- no basis
        exists to conclude it -- and the older reading is deliberately NOT
        carried in the detail, because presenting it is the defect this record
        exists to prevent. What the reader gets instead is the outstanding run's
        own identity, so the gap is nameable and a later run over the same
        artifacts settles it.
        """
        return TechnicalEvidenceObservation(
            check_kind="smoke",
            state="unavailable",
            observed_at_utc=claim.observed_at_utc,
            subject_source_sha256=claim.subject_source_sha256,
            subject_ex5_sha256=claim.subject_ex5_sha256,
            detail=CheckDetail(
                basis=(
                    "a native smoke run was recorded as started against this version's exact "
                    "instrumented source and compiled binary"
                ),
                pending_run_identity=claim.run_identity,
                reason=(
                    "a native smoke run over this version's exact source and binary has a "
                    "durable claim and no durable result, so its verdict was never observed; "
                    "the previous reading cannot be presented as the latest known result and "
                    "this check stays unqualified until a matching run is persisted"
                ),
            ),
        )

    @staticmethod
    def _smoke_rows_reading(
        *,
        provenance: NativeAuthorshipProvenance | _SmokeSubject,
        rows: tuple[LibraryNativeSmokeReceiptRecord, ...],
    ) -> TechnicalEvidenceObservation | None:
        """The CURRENT smoke reading of one authorship's claim/observation history.

        THE ROW ORDER IS THE CAUSALITY, and it is the reason both phases live in
        one append-only history: a claim is appended before its run and the
        observation after it, so the newest row about an artifact pair is a
        claim exactly while that run's result is outstanding. Reporting that
        position as unqualified is what keeps a run whose persistence failed
        from being silently replaced by an earlier PASS.

        `None` means NO row is about this version and no observation exists at
        all (claims about other artifacts only), which leaves the caller to
        report the honest absence it has.

        A row whose document will not rebuild is a REFUSAL, not a blank: an
        immutable row that disagrees with itself cannot be read as either a pass
        or an absence, and silently degrading it to `missing` would let a
        tampered row travel as an ordinary incomplete version.

        SHARED BY BOTH THE WRITE PATH AND THE READ PROJECTION, deliberately.
        `_native_smoke_observation()` decides what a publication records, and
        `current_native_smoke_check()` decides what a reader is told BEFORE any
        register retry -- and a second implementation of this rule is how a
        version would be reported qualified while the next publication call
        decides otherwise.
        """
        parsed: list[
            tuple[LibraryNativeSmokeReceiptRecord, NativeSmokeObservation | NativeSmokeClaim]
        ] = []
        for row in rows:
            try:
                evidence = (
                    NativeSmokeClaim.from_document(row.document)
                    if row.is_claim
                    else NativeSmokeObservation.from_document(row.document)
                )
            except PublicationContractError as exc:
                kind = "claim" if row.is_claim else "observation"
                raise ProvenanceMismatchError(
                    f"the stored native smoke {kind} {row.smoke_receipt_id!r} is not a "
                    f"usable {kind}: {exc}"
                ) from exc
            parsed.append((row, evidence))
        subject = (provenance.instrumented_source_sha256, provenance.ex5_sha256)
        subject_rows = [
            item
            for item in parsed
            if (item[1].subject_source_sha256, item[1].subject_ex5_sha256) == subject
        ]
        if subject_rows:
            _newest_row, newest = subject_rows[-1]
            if isinstance(newest, NativeSmokeClaim):
                return StrategyLibraryPublicationService._unpersisted_smoke_run_observation(
                    claim=newest
                )
            return StrategyLibraryPublicationService._smoke_observation_reading(
                provenance=provenance,
                observations=[
                    evidence
                    for _row, evidence in subject_rows
                    if isinstance(evidence, NativeSmokeObservation)
                ],
            )
        observations = [
            evidence
            for _row, evidence in parsed
            if isinstance(evidence, NativeSmokeObservation)
        ]
        if not observations:
            return None
        return StrategyLibraryPublicationService._smoke_observation_reading(
            provenance=provenance, observations=observations
        )

    @staticmethod
    def current_native_smoke_check(
        publication: StrategyLibraryPublicationRepository,
        *,
        current: Sequence[LibraryTechnicalEvidenceRecord | None],
    ) -> CheckQualification | None:
        """The smoke check re-derived from the RUNS' OWN history, or `None`.

        WHY A READ PROJECTION NEEDS THIS AT ALL. `strategy_library_technical_evidence`
        is a SNAPSHOT: it records what was true when the publication ran. A smoke
        run taken afterwards writes migration-089 rows and does NOT touch that
        snapshot, so `qualification_for_version()` -- and every read projection built
        on it -- used to keep reporting the old PASS until somebody called
        `register_native_authorship()` again. That is a read that outlives its own
        evidence: the newest durable fact about an artifact pair was a CLAIM whose
        result never arrived, and the projection still answered `passed`.

        THE RULE IS THE PUBLICATION RULE, NOT A SECOND ONE. The rows are read and
        interpreted by `_smoke_rows_reading()` -- the SAME function
        `_native_smoke_observation()` calls during a publication -- so a reader and a
        later re-registration cannot answer differently about one authorship.

        `current` is `current_technical_evidence()`'s tuple. `None` is returned
        when there is nothing to overlay: no evidence row carries a context, or the
        authorship has no migration-089 row at all (the legacy lifecycle reading and
        the honest `missing` both stand). A row whose document will not rebuild is
        still a REFUSAL, exactly as it is on the write path.

        NOTHING EXECUTES AND NOTHING IS ACCEPTED FROM A CALLER. There is no
        terminal seam here, no repeat of the smoke run, and no argument through
        which a verdict, a digest or a path could arrive: the only inputs are rows
        this codebase's own writers produced.
        """
        return native_smoke_check_from_rows(
            current=current,
            rows_for=lambda design_id, campaign_id: publication.list_native_smoke_rows(
                design_id=design_id, campaign_id=campaign_id
            ),
        )

    @staticmethod
    def _native_smoke_check_from_rows(
        *,
        current: Sequence[LibraryTechnicalEvidenceRecord | None],
        rows_for,
    ) -> CheckQualification | None:
        context = _newest_evidence_context(current)
        if context is None:
            return None
        subject = _smoke_subject_from_context(context)
        if subject is None:
            return None
        rows = rows_for(subject.design_id, subject.campaign_id)
        if not rows:
            return None
        reading = StrategyLibraryPublicationService._smoke_rows_reading(
            provenance=subject, rows=rows
        )
        if reading is None:
            return None
        return CheckQualification(
            check_kind="smoke",
            state=reading.state,
            recorded=True,
            observed_at_utc=reading.observed_at_utc,
            context=dict(context),
            detail=reading.detail.to_document(),
        )

    @staticmethod
    def _smoke_subject_mismatches(
        *,
        provenance: NativeAuthorshipProvenance | _SmokeSubject,
        observation: NativeSmokeObservation | NativeSmokeClaim,
    ) -> tuple[tuple[str, str, str], ...]:
        """Every way one receipt fails to describe this version's chain.

        The digests are the load-bearing part: a receipt qualifies an artifact
        only if it observed THE SAME instrumented source and THE SAME compiled
        binary this version pins, and if the compile receipt it was taken under
        is the same pair. Everything else -- identity, market, kernel -- closes
        the remaining ways an unrelated observation could look applicable.

        THE GENERATION ATTEMPT IS COMPARED ONE-DIRECTIONALLY, and that is the
        ordering this feature exists to support rather than a hole. The
        qualifying smoke run happens BEFORE the mint, so for a first authorship
        no attempt exists yet and the receipt legitimately records `None` while
        the post-mint provenance names one; refusing that would refuse the
        ordinary path. The reverse -- a receipt that NAMES generation authority
        qualifying a version that records none -- is a mismatch, and two
        different attempts never qualify each other.
        """
        mismatches: list[tuple[str, str, str]] = []
        for field, expected, observed in (
            ("strategy_id", provenance.strategy_id, observation.strategy_id),
            ("symbol", provenance.symbol, observation.symbol),
            ("timeframe", provenance.timeframe, observation.timeframe),
            ("kernel_version", provenance.kernel_version, observation.kernel_version),
            (
                "subject_source_sha256",
                provenance.instrumented_source_sha256,
                observation.subject_source_sha256,
            ),
            ("subject_ex5_sha256", provenance.ex5_sha256, observation.subject_ex5_sha256),
            (
                "receipt_source_sha256",
                provenance.instrumented_source_sha256,
                observation.receipt_source_sha256,
            ),
            ("receipt_ex5_sha256", provenance.ex5_sha256, observation.receipt_ex5_sha256),
        ):
            if expected != observed:
                mismatches.append((field, expected, observed))
        attempt_expected = provenance.generation_attempt_id
        attempt_observed = observation.generation_attempt_id
        if attempt_observed is not None and attempt_observed != attempt_expected:
            mismatches.append(
                ("generation_attempt_id", str(attempt_expected), attempt_observed)
            )
        return tuple(mismatches)

    def _lifecycle_smoke_context(
        self, *, provenance: NativeAuthorshipProvenance, timestamp: str
    ) -> TechnicalEvidenceObservation | None:
        """Resolve smoke from the candidate's OWN durable lifecycle record -- and
        refuse to call it a PASS.

        WHAT THE RECORD ACTUALLY CARRIES, precisely, because assuming more than
        this is the defect this method's fail-closed shape exists to prevent.
        `rtb.campaign.pipeline.record_smoke_result()` does derive its verdict
        from a REAL parsed `rtb.tester.report.BacktestReport`, but it is NOT the
        only writer of the `SMOKE_TEST_PASSED` transition:

        - `rtb.campaign.machine.transition()` is public and refuses only the
          write-once targets (OOS, the three robustness gates, `OPTIMIZED`,
          `APPROVED_FOR_DEMO`) -- `SMOKE_TEST_PASSED` is not one of them, so a
          caller holding a `COMPILED` candidate and a usage snapshot reaches the
          same state with no report and an arbitrary `reason=`;
        - `rtb.storage.campaigns.TransitionLogRepository.append()` writes the
          same rows directly.

        And the row itself carries `(from_state, to_state, reason,
        occurred_at_utc)` and nothing else -- no source digest, no binary
        digest, no compile receipt, no report. The binding this evidence table's
        subject columns exist to state is therefore unavailable from the row,
        and nothing else in the chain supplies it: the candidate's minted
        `code_sha256` and the receipt describe the compiled binary, while the
        transition describes nothing at all. A row that cannot be bound to the
        source and binary of THIS version cannot qualify it.

        THEREFORE A `SMOKE_TEST_PASSED` ROW IS RETAINED AS HISTORICAL CONTEXT
        ONLY: the observation is `unavailable` -- a truthful statement that a
        lifecycle record exists and qualifies nothing -- and the reason names
        the transition's own recorded moment where that moment is a canonical
        UTC timestamp (an unattributable one is described rather than embedded,
        so no unchecked text reaches an immutable row). The trade count, when
        the record's reason text states one, travels as DISCLOSURE beside that
        state and never as evidence.

        `passed` CANNOT BE PRODUCED HERE AT ALL, and that is unchanged by the
        native rows landing: a lifecycle row still cannot say which artifacts a
        run observed. This method is reached only when this authorship has NO
        migration-089 row about it at all -- neither an observation nor a claim
        naming these artifacts -- so it returns `None` -- never a PASS --
        when no such transition exists (the read is scoped to this candidate's
        own row id, so no other candidate's run can qualify this chain) or when
        the lifecycle read itself fails: the check is re-derivable on the next
        call, so degrading to an honest absence is better than failing a
        publication that has nothing else wrong with it.
        """
        try:
            rows = TransitionLogRepository(self._conn).list_for_candidate(
                provenance.candidate_row_id
            )
        except sqlite3.DatabaseError:
            return None
        passes = [row for row in rows if row.to_state == "SMOKE_TEST_PASSED"]
        if not passes:
            return None
        transition = passes[-1]
        recorded_at = (
            str(transition.occurred_at_utc)
            if _is_canonical_timestamp(transition.occurred_at_utc)
            else "a moment that is not a canonical UTC timestamp"
        )
        return TechnicalEvidenceObservation(
            check_kind="smoke",
            state="unavailable",
            observed_at_utc=timestamp,
            detail=CheckDetail(
                reason=(
                    f"the candidate's native lifecycle records SMOKE_TEST_PASSED at {recorded_at}, "
                    "which is retained as historical context only: the row carries no source "
                    "or binary digest, the transition is reachable through the public state "
                    "machine without any smoke run, and this authorship has no native smoke "
                    "receipt to qualify it"
                ),
                trades=_smoke_trades(transition.reason),
            ),
        )

    def _static_observation(
        self,
        *,
        provenance: NativeAuthorshipProvenance,
        timestamp: str,
        design_id: str,
    ) -> TechnicalEvidenceObservation:
        design = self._design(design_id)
        report = (
            _run_limit_verification_static_checks(
                provenance.authored_source.encode("utf-8"), design,
            ) if _requires_limit_verification(design)
            else run_static_checks(
                provenance.authored_source, design,
                require_dependency_declarations=provenance.generation_attempt_id is not None,
            )
        )
        return TechnicalEvidenceObservation(
            check_kind="static",
            state="passed" if report.passed else "failed",
            observed_at_utc=timestamp,
            subject_source_sha256=provenance.instrumented_source_sha256,
            subject_ex5_sha256=provenance.ex5_sha256,
            detail=CheckDetail(
                basis="static analysis re-run over the retained authored source and frozen design",
                passed=report.passed,
                findings=tuple(
                    (finding.code.value, finding.severity.value, finding.line)
                    for finding in report.findings
                ),
            ),
        )

    def _record_observation(
        self,
        *,
        version_id: str,
        provenance: NativeAuthorshipProvenance,
        observation: TechnicalEvidenceObservation,
        context,
        recorded_at_utc: str,
    ) -> None:
        """Append one observation (see `_prepare_observation`)."""
        self._publication.register_prepared_technical_evidence(
            self._prepare_observation(
                version_id=version_id, provenance=provenance, observation=observation,
                context=context, recorded_at_utc=recorded_at_utc))

    def _prepare_observation(
        self,
        *,
        version_id: str,
        provenance: NativeAuthorshipProvenance,
        observation: TechnicalEvidenceObservation,
        context,
        recorded_at_utc: str,
    ) -> PreparedLibraryRow:
        """Prepare one observation row, downgrading a mismatched subject to `stale`.

        The downgrade is the whole safety of this method: a caller may hand this
        library a GENUINE pass, but only one taken against THIS chain's source
        and binary may be recorded as `passed`. A verdict observed elsewhere is
        recorded as `stale` -- a truthful statement that an observation exists
        and does not describe this version -- and can never qualify anything.
        """
        state = observation.state
        detail = observation.detail
        if state not in ("missing", "unavailable"):
            mismatches: list[tuple[str, str, str]] = []
            if observation.subject_source_sha256 != provenance.instrumented_source_sha256:
                mismatches.append(
                    (
                        "subject_source_sha256",
                        provenance.instrumented_source_sha256,
                        str(observation.subject_source_sha256),
                    )
                )
            if observation.subject_ex5_sha256 != provenance.ex5_sha256:
                mismatches.append(
                    (
                        "subject_ex5_sha256",
                        provenance.ex5_sha256,
                        str(observation.subject_ex5_sha256),
                    )
                )
            if mismatches:
                state = "stale"
                detail = CheckDetail(
                    basis=detail.basis,
                    evidence_floor_cleared=detail.evidence_floor_cleared,
                    example_verdicts=detail.example_verdicts,
                    findings=detail.findings,
                    outcome=detail.outcome,
                    passed=detail.passed,
                    reason=(
                        "the observation does not describe this version's instrumented source "
                        "and binary"
                    ),
                    records_observed=detail.records_observed,
                    subject_mismatch=tuple(mismatches),
                    trades=detail.trades,
                )
        return self._prepare_observation_values(
            version_id=version_id, provenance=provenance, observation=observation,
            state=state, detail=detail, context=context, recorded_at_utc=recorded_at_utc)

    def _prepare_observation_values(self, *, version_id, provenance, observation, state, detail,
                                    context, recorded_at_utc):
        context_json = _canonical(context.to_document())
        detail_json = _canonical(detail.to_document())
        evidence_id = (
            "ev-"
            + sha256_hex(
                _canonical(
                    {
                        "check_kind": observation.check_kind,
                        "context_sha256": sha256_hex(context_json.encode()),
                        "detail_sha256": sha256_hex(detail_json.encode()),
                        "observed_at_utc": observation.observed_at_utc,
                        "state": state,
                        "subject_ex5_sha256": observation.subject_ex5_sha256,
                        "subject_source_sha256": observation.subject_source_sha256,
                        "version_id": version_id,
                    }
                ).encode()
            )[:32]
        )
        return prepare_technical_evidence_row(
            evidence_id=evidence_id,
            version_id=version_id,
            provenance_sha256=provenance.provenance_sha256,
            check_kind=observation.check_kind,
            state=state,
            subject_source_sha256=observation.subject_source_sha256,
            subject_ex5_sha256=observation.subject_ex5_sha256,
            design_id=provenance.design_id,
            campaign_id=provenance.campaign_id,
            candidate_id=provenance.candidate_id,
            context=json.loads(context_json),
            detail=json.loads(detail_json),
            observed_at_utc=observation.observed_at_utc,
            recorded_at_utc=recorded_at_utc,
        )

    @staticmethod
    def _require_exposed_inputs(
        supported_inputs: Sequence[LibrarySupportedInput],
        *,
        design: StrategyDesign,
        design_id: str,
    ) -> None:
        """Refuse a supported-input contract the FROZEN DESIGN contradicts.

        A NAME ALONE IS NOT A CONTRACT, which is the defect this closes: an
        input may exist and still be declared with the wrong type or with
        bounds the frozen design forbids. Either one is a false statement about
        what a later evaluation can configure -- `FastPeriod` declared as
        `string`, `InpMaxPositions` declared as `float`, or a range reaching
        past the design's own ceiling -- and every such claim would be buried in
        an immutable manifest digest, so it has to be refused here rather than
        reported later.

        WHERE THE AUTHORITY COMES FROM. A declared design parameter's kind is
        its `ParameterDefinition.type` and its range is that definition's own
        `minimum`/`maximum`. A kernel-owned input's kind comes from
        `rtb.flow.staticcheck._RESERVED_INPUT_TYPES` -- the same table the
        static checker uses to bind a reserved input's DECLARED MQL5 type -- and
        its range from the design fields that input populates
        (`execution.max_positions`, `PositionSizing`'s bounds and frozen
        `risk_per_trade`/`fixed_lot`). Narrowing is allowed; WIDENING is not,
        because a wider range claims a configuration the frozen design does not
        have.

        `required` is deliberately not compared: the design's own default makes
        a parameter optional for ITS evaluation, while the contract states
        whether a LATER evaluation must supply one -- those are different
        questions, and inventing an equality between them would refuse honest
        contracts.
        """
        for item in supported_inputs:
            if not isinstance(item, LibrarySupportedInput):
                raise PublicationContractError(
                    "supported_inputs must be LibrarySupportedInput values"
                )
        frozen = _frozen_input_contract(design)
        unknown = sorted(item.name for item in supported_inputs if item.name not in frozen)
        if unknown:
            raise PublicationContractError(
                f"supported inputs {', '.join(unknown)} are not declared by design "
                f"{design_id!r}; a version may expose only inputs the design and the audited "
                "kernel actually define"
            )
        for item in supported_inputs:
            contract = frozen[item.name]
            if item.kind != contract.kind:
                raise PublicationContractError(
                    f"supported input {item.name!r} is declared kind {item.kind!r}, but the "
                    f"frozen design defines it as {contract.kind!r}; a contract that changes "
                    "an input's type would be a false statement about what a later evaluation "
                    "can configure"
                )
            if contract.kind not in ("integer", "float"):
                if item.minimum is not None or item.maximum is not None:
                    raise PublicationContractError(
                        f"supported input {item.name!r} is {contract.kind!r}, so numeric bounds "
                        "cannot describe it"
                    )
                continue
            if contract.minimum is not None and item.minimum is None:
                raise PublicationContractError(
                    f"supported input {item.name!r} omits its frozen lower bound "
                    f"{contract.minimum!r}; numeric contracts must retain every finite source "
                    "bound"
                )
            if contract.maximum is not None and item.maximum is None:
                raise PublicationContractError(
                    f"supported input {item.name!r} omits its frozen upper bound "
                    f"{contract.maximum!r}; numeric contracts must retain every finite source "
                    "bound"
                )
            if (
                contract.minimum is not None
                and item.minimum is not None
                and item.minimum < contract.minimum
            ):
                raise PublicationContractError(
                    f"supported input {item.name!r} declares minimum {item.minimum!r} below the "
                    f"frozen design's own lower bound {contract.minimum!r}; a contract may "
                    "narrow a range, never widen it"
                )
            if (
                contract.maximum is not None
                and item.maximum is not None
                and item.maximum > contract.maximum
            ):
                raise PublicationContractError(
                    f"supported input {item.name!r} declares maximum {item.maximum!r} above the "
                    f"frozen design's own upper bound {contract.maximum!r}; a contract may "
                    "narrow a range, never widen it"
                )
            if (
                item.minimum is not None
                and item.maximum is not None
                and item.minimum > item.maximum
            ):
                raise PublicationContractError(
                    f"supported input {item.name!r} declares a minimum above its own maximum"
                )

    # -- resolution internals ---------------------------------------------

    def _campaign(self, campaign_key: str) -> Campaign:
        try:
            return CampaignRepository(self._conn).get(campaign_key)
        except KeyError as exc:
            raise ProvenanceUnavailableError(
                f"native campaign {campaign_key!r} is not registered"
            ) from exc

    def _candidate(self, candidate_key: str) -> Candidate:
        try:
            return CandidateRepository(self._conn).get(candidate_key)
        except KeyError as exc:
            raise ProvenanceUnavailableError(
                f"native candidate {candidate_key!r} is not registered"
            ) from exc

    @staticmethod
    def _require_native_ownership(
        record: StrategyDesignRecord,
        *,
        campaign: Campaign,
        candidate: Candidate,
        design_key: str,
    ) -> None:
        """Refuse a chain whose native identities do not agree with each other.

        The design's OWN campaign and mint status are checked before this runs,
        so the diagnostic order is: the design is not minted (the caller's real
        problem) before two identities disagree.
        """
        if candidate.campaign_id != campaign.id:
            raise ProvenanceMismatchError(
                f"candidate {candidate.candidate_id!r} belongs to campaign row "
                f"{candidate.campaign_id!r}, not to the named campaign {campaign.campaign_id!r}"
            )
        if record.candidate_id != candidate.id:
            raise ProvenanceMismatchError(
                f"design {design_key!r} minted candidate row {record.candidate_id!r}, not the "
                f"named candidate {candidate.candidate_id!r}"
            )

    def _design(self, design_id: str) -> StrategyDesign:
        record = StrategyDesignRepository(self._conn).get(design_id)
        if record is None:
            raise ProvenanceUnavailableError(f"native design {design_id!r} is not registered")
        return StrategyDesign.model_validate_json(record.design_json)

    @staticmethod
    def _resolve_artifacts(
        record: StrategyDesignRecord,
        *,
        design: StrategyDesign,
        workspace_root: str | Path,
    ) -> tuple[str, str, Mapping[str, object], Path, Path]:
        design_key = record.design_id
        try:
            mq5_path, ex5_path, design_root = _resolve_artifact_paths(
                workspace_root, design_key, design.strategy_id
            )
        except FlowError as exc:
            raise ProvenanceUnavailableError(
                f"design {design_key!r} has no usable workspace: {exc}"
            ) from exc
        if _is_symlink_or_junction(mq5_path) or not mq5_path.is_file():
            raise ProvenanceUnavailableError(
                f"authored source {mq5_path} is missing or a redirect for design {design_key!r}"
            )
        if _is_symlink_or_junction(ex5_path) or not ex5_path.is_file():
            raise ProvenanceUnavailableError(
                f"compiled artifact {ex5_path} is missing or a redirect for design {design_key!r}"
            )
        try:
            _check_no_symlink_ancestor(mq5_path, base=design_root, error_type=FlowError)
            _check_no_symlink_ancestor(ex5_path, base=design_root, error_type=FlowError)
        except FlowError as exc:
            raise ProvenanceUnavailableError(
                f"design {design_key!r} workspace path is redirected: {exc}"
            ) from exc
        try:
            receipt = _read_compile_receipt(design_root, design_key, design.strategy_id)
        except FlowError as exc:
            raise ProvenanceUnavailableError(str(exc)) from exc
        try:
            instrumented_sha = hash_ea_source(mq5_path)
            ex5_sha = _hash_ex5(ex5_path)
        except (OSError, UnicodeError, ValueError) as exc:
            raise ProvenanceUnavailableError(
                f"design {design_key!r} workspace artifacts could not be hashed: {exc}"
            ) from exc
        return instrumented_sha, ex5_sha, receipt, design_root, mq5_path

    def _resolve_kernel(self, design_root: Path) -> tuple[tuple[LibraryDependency, ...], str]:
        try:
            kernel_hashes = _kernel_hashes(self._kernel_root)
            _verify_kernel_integrity(design_root, self._kernel_root, kernel_hashes)
            kernel_version = _read_kernel_version_from_workspace(design_root)
        except (FlowError, OSError, UnicodeError) as exc:
            raise ProvenanceUnavailableError(
                f"the workspace kernel copy is not the audited kernel: {exc}"
            ) from exc
        dependencies = tuple(
            LibraryDependency(path=f"Include/RTB/{name}", sha256=digest)
            for name, digest in sorted(kernel_hashes.items())
        )
        return dependencies, kernel_version

    @staticmethod
    def _resolve_generation_authority(
        conn: sqlite3.Connection,
        *,
        design_key: str,
        candidate_key: str,
        ex5_sha256: str,
    ) -> tuple[GenerationAttempt | None, GenerationSeed | None]:
        repository = GenerationAttemptRepository(conn)
        try:
            selected = repository.selected(candidate_key)
        except ValueError:
            selected = None
        if selected is not None and selected.attempt is not None and selected.seed is not None:
            attempt, seed = selected.attempt, selected.seed
        else:
            latest = repository.latest(design_key)
            if latest is None:
                return None, None
            if latest.candidate_key != candidate_key:
                raise ProvenanceMismatchError(
                    f"design {design_key!r} records a generation attempt for candidate "
                    f"{latest.candidate_key!r}, not for the named candidate {candidate_key!r}"
                )
            if latest.state != "SUCCEEDED":
                raise ProvenanceUnavailableError(
                    f"design {design_key!r}'s latest generation attempt is {latest.state!r}; an "
                    "unsuccessful attempt has no authored source authority"
                )
            try:
                seed = repository.seed(latest.attempt_id)
            except ValueError as exc:
                raise ProvenanceUnavailableError(
                    f"design {design_key!r}'s generation attempt has no usable seed: {exc}"
                ) from exc
            attempt = latest
        code_sha256 = repository.code_sha256(attempt.attempt_id)
        if code_sha256 != ex5_sha256:
            raise ProvenanceMismatchError(
                f"generation attempt {attempt.attempt_id!r} authorized compiled artifact "
                f"{code_sha256!r}, which is not the artifact on disk ({ex5_sha256!r})"
            )
        return attempt, seed

    @staticmethod
    def _authored_from_seed(
        seed: GenerationSeed, *, instrumented_sha256: str, run_timeframe: str | None = None
    ) -> tuple[str, str, tuple[tuple[str, str, int], ...]]:
        if seed.source_sha256 != instrumented_sha256:
            raise ProvenanceMismatchError(
                "the generation seed's instrumented source does not match the workspace source; "
                "the original authored bytes cannot be recovered from an unrelated seed"
            )
        try:
            plan = json.loads(seed.plan_json)
        except ValueError as exc:
            raise ProvenanceMismatchError(
                f"the generation seed records an unusable plan document: {exc}"
            ) from exc
        if not isinstance(plan, dict):
            raise ProvenanceMismatchError("the generation seed plan is not a JSON object")
        authored = plan.get("authored_source")
        authored_sha = plan.get("authored_source_sha256")
        if not isinstance(authored, str) or not isinstance(authored_sha, str):
            raise ProvenanceUnavailableError(
                "the generation seed records no authored source; the reusable original is "
                "unavailable rather than assumed"
            )
        digest = sha256_hex(authored.encode("utf-8"))
        if digest != authored_sha:
            raise ProvenanceMismatchError(
                "the generation seed's authored source does not hash to its own recorded "
                "digest; refusing to publish bytes the authority does not describe"
            )
        dependencies = _plan_dependencies(plan.get("dependencies"))
        if has_relative_declarations(authored):
            if _parse_dependencies(authored, run_timeframe=run_timeframe) != dependencies:
                raise ProvenanceMismatchError(
                    "authored relative dependencies differ from generation seed"
                )
        return authored, digest, dependencies

    @staticmethod
    def _workspace_authored_source(
        path: Path, *, instrumented_sha256: str, run_timeframe: str | None = None
    ) -> tuple[str, str, tuple[tuple[str, str, int], ...]]:
        """Recover the original when NO generation authority exists.

        Without an attempt the workspace `.mq5` is the authored source by
        construction: the only instrumentation writer in this codebase records
        an attempt BEFORE it writes instrumented bytes. The marker refusal below
        is a second, cheap guard against a source carrying that instrumentation
        while claiming to be an original.
        """
        try:
            authored_bytes = path.read_bytes()
            authored = authored_bytes.decode("utf-8")
        except (OSError, UnicodeError) as exc:
            raise ProvenanceUnavailableError(
                f"authored source {path} could not be read: {exc}"
            ) from exc
        if sha256_hex(authored_bytes) != instrumented_sha256:
            raise ProvenanceMismatchError(
                "the workspace source changed while the chain was being resolved"
            )
        if _looks_instrumented(authored):
            raise ProvenanceUnavailableError(
                f"authored source {path} carries the generation instrumentation but this "
                "candidate records no successful generation authority; the original authored "
                "bytes cannot be recovered, and instrumented bytes are never filed as one"
            )
        return (
            authored, instrumented_sha256,
            _parse_dependencies(authored, run_timeframe=run_timeframe),
        )


class _SmokeSubject(NamedTuple):
    """The subject a smoke receipt is compared against, rebuilt from STORAGE.

    The write path compares a receipt against the resolved
    `NativeAuthorshipProvenance`; a READ projection has no workspace to resolve
    one from and must not invent one, so it rebuilds the same nine facts from the
    evidence row's own stored CONTEXT -- the chain document migration 087 binds
    to the version. Both shapes carry these exact attribute names, which is what
    lets `_smoke_subject_mismatches` have ONE implementation instead of a write
    rule and a read rule that could disagree.

    `design_id`/`campaign_id` are carried as well because they are what scopes
    the row lookup (`list_native_smoke_rows` is keyed by both); the comparison
    itself does not read them.
    """

    design_id: str
    campaign_id: str
    strategy_id: str
    symbol: str
    timeframe: str
    kernel_version: str
    instrumented_source_sha256: str
    ex5_sha256: str
    generation_attempt_id: str | None


def native_smoke_check_from_rows(
    *,
    current: Sequence[LibraryTechnicalEvidenceRecord | None],
    rows_for,
) -> CheckQualification | None:
    """`current_native_smoke_check()`'s rule over smoke rows from any source (T4a).

    `rows_for(design_id, campaign_id)` returns that subject's migration-089 rows
    in insertion order, exactly as `list_native_smoke_rows()` does; the durable
    version authority supplies them from its authenticated snapshot. One rule,
    so the origin reader and the durable reader cannot disagree.
    """
    return StrategyLibraryPublicationService._native_smoke_check_from_rows(
        current=current, rows_for=rows_for
    )


def _newest_evidence_context(
    current: Sequence[LibraryTechnicalEvidenceRecord | None],
) -> Mapping[str, Any] | None:
    """The newest stored evidence CONTEXT, or `None` when none can be read.

    Every evidence row of one version carries the SAME chain context -- migration
    087 binds the row to the version's provenance digest -- so the newest one is
    as good as any and taking the newest avoids depending on which kinds happen
    to be present. A slot that is `None` (nothing ever recorded for that kind) or
    a context that is not a JSON object leaves the caller to report the absence
    it has rather than guess a subject.
    """
    for row in reversed(current):
        if row is None:
            continue
        parsed = json.loads(row.context_json)
        if isinstance(parsed, dict):
            return parsed
    return None


def _smoke_subject_from_context(
    context: Mapping[str, Any],
) -> _SmokeSubject | None:
    """Rebuild one comparable smoke subject, or `None` if a field is unusable.

    `generation_attempt_id` is the one nullable field, and it stays nullable here
    for the same reason it is nullable everywhere else: the qualifying run is an
    AUTHORING tool and precedes the mint, so a receipt legitimately records no
    attempt at all. Every other field must be non-empty text, because a subject
    rebuilt from a half-written context would compare equal to nothing and report
    every receipt as `stale`.
    """
    fields: dict[str, str] = {}
    for name in (
        "design_id",
        "campaign_id",
        "strategy_id",
        "symbol",
        "timeframe",
        "kernel_version",
        "instrumented_source_sha256",
        "ex5_sha256",
    ):
        value = context.get(name)
        if not isinstance(value, str) or not value:
            return None
        fields[name] = value
    attempt = context.get("generation_attempt_id")
    if attempt is not None and not isinstance(attempt, str):
        return None
    return _SmokeSubject(
        design_id=fields["design_id"],
        campaign_id=fields["campaign_id"],
        strategy_id=fields["strategy_id"],
        symbol=fields["symbol"],
        timeframe=fields["timeframe"],
        kernel_version=fields["kernel_version"],
        instrumented_source_sha256=fields["instrumented_source_sha256"],
        ex5_sha256=fields["ex5_sha256"],
        generation_attempt_id=attempt,
    )


def qualification_from_evidence(
    *,
    version_id: str,
    provenance_sha256: str,
    current: Sequence[LibraryTechnicalEvidenceRecord | None],
    smoke_override: CheckQualification | None = None,
) -> TechnicalQualification:
    """The ONE row-to-qualification projection this package has.

    Extracted from `StrategyLibraryPublicationService.qualification_for_version`
    when the read-only reuse preview (T3) needed the same projection: two
    implementations of "what state is this check in" would eventually disagree,
    and the one a reader trusted would be whichever they happened to open.

    `current` is `StrategyLibraryPublicationRepository.current_technical_evidence()`'s
    tuple -- one slot per `LIBRARY_CHECK_KINDS` member, in that order, `None`
    where nothing was ever recorded. A `None` slot becomes a `missing` check
    with `recorded=False`, which is a DIFFERENT fact from a recorded `missing`
    row, and the projection keeps them apart rather than collapsing both into a
    blank.

    `smoke_override` is the smoke slot, replaced wholesale, when the RUNS' OWN
    append-only history has something newer to say than the stored snapshot. It is
    an explicit parameter rather than something this function resolves for itself
    because the projection stays a PURE row-to-state mapping: the caller -- which
    already holds the repository -- does the one read that needs a repository, and
    `StrategyLibraryPublicationService.current_native_smoke_check()` owns the
    rule. `None` (the default) means "the stored snapshot is the newest fact",
    which is what a caller with no native smoke row at all gets.
    """
    if len(current) != len(LIBRARY_CHECK_KINDS):
        raise PublicationContractError(
            "the current technical evidence must carry one slot per check kind"
        )
    checks: list[CheckQualification] = []
    for check_kind, row in zip(LIBRARY_CHECK_KINDS, current, strict=True):
        if check_kind == "smoke" and smoke_override is not None:
            checks.append(smoke_override)
            continue
        if row is None:
            checks.append(
                CheckQualification(
                    check_kind=check_kind,
                    state="missing",
                    recorded=False,
                    detail={
                        "reason": (
                            "no evidence row exists for this check on this version; nothing was "
                            "ever observed for it"
                        )
                    },
                )
            )
            continue
        checks.append(
            CheckQualification(
                check_kind=check_kind,
                state=row.state,
                recorded=True,
                observed_at_utc=row.observed_at_utc,
                context=json.loads(row.context_json),
                detail=json.loads(row.detail_json),
            )
        )
    return TechnicalQualification(
        version_id=version_id,
        provenance_sha256=provenance_sha256,
        checks=tuple(checks),
    )


def _canonical(document: Mapping[str, object]) -> str:
    """The one canonical encoder this module writes through.

    `allow_nan=False` keeps a non-finite number out of an immutable digest: a
    silently coerced `null` would make two different payloads share an identity.
    """
    return json.dumps(dict(document), sort_keys=True, separators=(",", ":"), allow_nan=False)


_SMOKE_RUN_IDENTITY = re.compile(r"^[0-9a-f]{32}$")
"""The shape of a smoke run identity: the token `verify_smoke()` mints per run."""


def _require_run_identity(value: object) -> str:
    """Validate a run identity as the opaque token the RUN itself minted.

    A run identity is minted by `verify_smoke()`, one per ACTUAL execution, and
    is deliberately not a parameter any caller controls. Enforcing its shape
    here is what keeps it an opaque token rather than free text a caller could
    aim at an existing run: a value that is not a minted token is refused by
    name. The STORED rows keep their own, format-agnostic check (non-empty
    text), so reading a row whose identity predates this rule reports the row
    rather than crashing the read path.
    """
    if not isinstance(value, str) or _SMOKE_RUN_IDENTITY.fullmatch(value) is None:
        raise PublicationContractError(
            "run_identity must be the 32-character hexadecimal token the smoke run itself "
            f"minted, not {value!r}; a caller never chooses it"
        )
    return value


def _smoke_row_id(prefix: str, document: Mapping[str, object]) -> str:
    """The row identity of one smoke phase: the digest of its WHOLE document.

    The identity and the replay comparison must cover the SAME facts. When the
    identity omitted the observed moment while the storage replay compared the
    whole document, a re-submission was refused as "already exists with
    different content" instead of converging -- and, worse, a THIRD run that
    returned a verdict the first run had also returned was answered with that
    conflict, so its real result never became durable and the older PASS stayed
    at the head of the history. Hashing the whole document removes the
    disagreement by construction: identical submissions replay, and any
    difference at all -- including the run identity, which is minted per
    execution -- is a different row.
    """
    return prefix + "-" + sha256_hex(_canonical(document).encode("utf-8"))[:32]


def _semantic_observation_content(observation: SemanticObservation) -> tuple[object, ...]:
    """Mint verdict identity, excluding the retry's caller-time spelling."""
    return (
        observation.outcome,
        observation.records_observed,
        observation.evidence_floor_cleared,
        observation.example_verdicts,
    )


def _require_timestamp(value: object) -> str:
    """Validate a UTC timestamp, through the storage layer's ONE validator.

    Imported rather than re-implemented so the accepted spelling cannot drift
    from the one migration 087's CHECK constraints accept: a service that
    accepted a value the schema refuses would fail at the insert instead of at
    the argument, which is exactly the diagnostic this avoids.
    """
    from rtb.storage.strategy_library import _require_timestamp_utc

    return _require_timestamp_utc(value, field="now_utc")


def _is_canonical_timestamp(value: object) -> bool:
    """Whether `value` is a UTC timestamp the evidence table can store.

    A predicate rather than a raise-and-catch at the call site, because the
    caller's question is "may this native record be stored?" and its answer for
    an unattributable timestamp is `unavailable` -- not a failed publication.
    """
    try:
        _require_timestamp(value)
    except StrategyLibraryContractError:
        return False
    return True


def verify_reuse_dispatch_provenance(
    conn: sqlite3.Connection,
    *,
    workspace_root: str | Path | None,
    design_id: str,
    candidate_id: str,
    staged_ex5_path: str | Path | None = None,
) -> None:
    """Fail closed unless this linked reuse still matches native target evidence.

    Unlike publication, dispatch must not need the configured blob or external
    kernel roots. The evaluation link selects immutable version metadata; the
    target's selected native generation seed supplies the original authored
    bytes, while its own workspace supplies the instrumented source, EX5,
    compile receipt and kernel copy.
    """
    if workspace_root is None:
        raise ProvenanceUnavailableError(
            "a linked library reuse has no target workspace root; dispatch provenance "
            "cannot be authenticated"
        )
    link_id = f"reuse-{_require_text(design_id, field='design_id')}"
    publication = StrategyLibraryPublicationRepository(conn)
    try:
        link = publication.get_evaluation_link(link_id)
    except (StrategyLibraryIntegrityError, StrategyLibraryContractError) as exc:
        raise ProvenanceMismatchError(
            f"reuse link {link_id!r} failed its stored digest validation ({type(exc).__name__})"
        ) from exc
    if link is None or link.design_id != design_id or link.campaign_id is None:
        raise ProvenanceUnavailableError(
            f"target design {design_id!r} has no complete native reuse link"
        )
    try:
        version = publication.get_version(link.version_id)
    except (StrategyLibraryIntegrityError, StrategyLibraryContractError) as exc:
        raise ProvenanceMismatchError(
            f"library version {link.version_id!r} failed its stored digest validation "
            f"({type(exc).__name__})"
        ) from exc
    if version is None or version.manifest_sha256 != link.manifest_sha256:
        raise ProvenanceMismatchError(
            f"reuse link {link_id!r} does not resolve to its exact immutable version manifest"
        )
    record = StrategyDesignRepository(conn).get(design_id)
    candidate = CandidateRepository(conn).get(candidate_id)
    if (
        record is None
        or candidate is None
        or record.candidate_id != candidate.id
        or (link.candidate_id is not None and link.candidate_id != candidate.id)
        or record.campaign_id != link.campaign_id
    ):
        raise ProvenanceMismatchError(
            f"reuse link {link_id!r} is not bound to the selected target design, candidate "
            "and campaign"
        )
    try:
        design = StrategyDesign.model_validate_json(record.design_json)
    except ValueError as exc:
        raise ProvenanceMismatchError(
            f"target design {design_id!r} has an invalid frozen declaration"
        ) from exc
    if _requires_limit_verification(design):
        # A minted LIMIT target has no authored receipt: its selected generation's
        # seed and code authority are the build witness, exactly as at publication.
        try:
            mq5_path, ex5_path, design_root = _resolve_artifact_paths(
                workspace_root, design_id, design.strategy_id,
            )
            generations = GenerationAttemptRepository(conn)
            selected = generations.selected(candidate_id)
            if selected is None:
                raise ValueError("no selected generation for the target candidate")
            _, instrumented_sha, ex5_sha = _verify_baked_limit_generation(
                generations, design, design_id=design_id, candidate_id=candidate_id,
                attempt_id=selected.attempt_id, mq5_path=mq5_path, ex5_path=ex5_path,
                design_root=design_root,
            )
        except (FlowError, ValueError, OSError) as exc:
            raise ProvenanceUnavailableError(f"baked LIMIT proof unavailable: {exc}") from exc
    else:
        instrumented_sha, ex5_sha, receipt, design_root, mq5_path = (
            StrategyLibraryPublicationService._resolve_artifacts(
                record, design=design, workspace_root=workspace_root
            )
        )
        if receipt["source_sha256"] != instrumented_sha or receipt["ex5_sha256"] != ex5_sha:
            raise ProvenanceMismatchError(
                "the target workspace compile receipt does not match its current source and EX5"
            )
    if record.code_sha256 != ex5_sha:
        raise ProvenanceMismatchError(
            "the target workspace EX5 digest differs from the candidate's native code digest"
        )
    attempt, seed = StrategyLibraryPublicationService._resolve_generation_authority(
        conn,
        design_key=design_id,
        candidate_key=candidate_id,
        ex5_sha256=ex5_sha,
    )
    if attempt is None or seed is None:
        raise ProvenanceUnavailableError(
            "linked reuse has no selected native generation seed; original authored source "
            "cannot be authenticated"
        )
    _authored_source, authored_sha, _indicator_dependencies = (
        StrategyLibraryPublicationService._authored_from_seed(
            seed, instrumented_sha256=instrumented_sha, run_timeframe=design.market.timeframe
        )
    )
    if authored_sha != version.source_sha256:
        raise ProvenanceMismatchError(
            "the target's original authored source digest differs from the selected library version"
        )

    dependencies = version.manifest.dependencies
    try:
        workspace_kernel_version = _read_kernel_version_from_workspace(design_root)
    except (FlowError, OSError, UnicodeError) as exc:
        raise ProvenanceUnavailableError(
            "the target workspace kernel version cannot be read"
        ) from exc
    if dependencies.kernel_version != workspace_kernel_version:
        raise ProvenanceMismatchError(
            "the target workspace kernel version differs from the selected version "
            "dependency manifest"
        )
    expected_paths: set[str] = set()
    for dependency in dependencies.dependencies:
        relpath = Path(dependency.path)
        if (
            relpath.is_absolute()
            or len(relpath.parts) != 3
            or relpath.parts[:2] != ("Include", "RTB")
            or ".." in relpath.parts
            or dependency.path in expected_paths
        ):
            raise ProvenanceMismatchError(
                "the selected version has an invalid or duplicate kernel dependency path"
            )
        expected_paths.add(dependency.path)
        dependency_path = design_root / relpath
        try:
            _check_no_symlink_ancestor(dependency_path, base=design_root, error_type=FlowError)
            digest = sha256_hex(dependency_path.read_bytes())
        except (FlowError, OSError) as exc:
            raise ProvenanceUnavailableError(
                f"target workspace dependency {dependency.path!r} is unavailable"
            ) from exc
        if digest != dependency.sha256:
            raise ProvenanceMismatchError(
                f"target workspace dependency {dependency.path!r} differs from its immutable "
                "version digest"
            )
    if not expected_paths:
        raise ProvenanceUnavailableError(
            "selected library version has no dependency manifest to authenticate the target "
            "kernel copy"
        )

    # The terminal receives the staged copy, not the workspace file inspected
    # above. Authenticate that exact dispatch subject against the native EX5
    # digest only after all workspace source, receipt, generation and kernel
    # provenance has passed. A correct source label or injected report label is
    # not evidence that this binary was actually dispatched.
    if staged_ex5_path is not None:
        try:
            staged_sha = sha256_hex(Path(staged_ex5_path).read_bytes())
        except OSError as exc:
            raise ProvenanceUnavailableError(
                "the staged target EX5 is unavailable for dispatch authentication"
            ) from exc
        if staged_sha != ex5_sha or staged_sha != record.code_sha256:
            raise ProvenanceMismatchError(
                "the staged target EX5 digest differs from the authenticated workspace EX5/code "
                "digest"
            )


def _kind_order(check_kind: str) -> int:
    """Canonical index of a check kind, used for every ordered projection."""
    return LIBRARY_CHECK_KINDS.index(check_kind)


def _plan_dependencies(value: object) -> tuple[tuple[str, str, int], ...]:
    """The indicator dependency declarations a generation plan recorded."""
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ProvenanceMismatchError(
            "the generation seed's dependency manifest is not a JSON array"
        )
    dependencies: list[tuple[str, str, int]] = []
    for item in value:
        if (
            not isinstance(item, list)
            or len(item) != 3
            or not isinstance(item[0], str)
            or not isinstance(item[1], str)
            or type(item[2]) is not int
        ):
            raise ProvenanceMismatchError(
                "the generation seed's dependency manifest is malformed"
            )
        dependencies.append((item[0], item[1], item[2]))
    return tuple(dependencies)


def _parse_dependencies(
    source: str, *, run_timeframe: str | None = None,
) -> tuple[tuple[str, str, int], ...]:
    """Parse the indicator dependency declarations of an authored source."""
    from rtb.tester.attestation import TickAttestationError, parse_mql_dependency_plan

    try:
        _probes, manifest = parse_mql_dependency_plan(source, run_timeframe=run_timeframe)
    except TickAttestationError as exc:
        raise ProvenanceMismatchError(
            f"the authored source declares no usable dependency manifest: {exc}"
        ) from exc
    return tuple((indicator, timeframe, int(warmup)) for indicator, timeframe, warmup in manifest)
