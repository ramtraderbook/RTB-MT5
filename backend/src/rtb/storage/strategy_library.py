"""Immutable strategy-library persistence (migration 086, feature
`reusable-strategy-library`, work unit T1).

WHAT THIS MODULE IS. Three append-only identity layers, kept deliberately
separate from the native campaign/design/strategy/candidate identities (which
this module only REFERENCES, never writes):

- `LibraryStrategyRecord` -- the stable, human-named library strategy.
- `LibraryVersionRecord`  -- one immutable authored source version, pinned by
  canonical digests: the source bytes, the dependency manifest, the supported
  input contract and the provenance digest all travel together.
- `LibraryEvaluationLinkRecord` -- one reuse of one version in one market
  evaluation, bound to that version's exact manifest digest and to the native
  identities of that evaluation. A native identity is all-or-nothing: naming a
  design or a candidate always requires the campaign they belong to, each must
  belong to it, and a named candidate must be the exact candidate the named
  design minted.

Reuse is not an approval. Nothing here grants, transfers or infers market
eligibility; an evaluation link records WHICH immutable version an evaluation
used, never that the evaluation passed.

NO CALLER-SUPPLIED PATHS. A version row stores the SHA-256 of its source
bytes, never a filename. The managed artifact root is selected once by the
application (`StrategyLibraryArtifactStore(root)`) and is constructor state,
so a record -- or an API client -- has no way to name a path.

WHY THE CONTRACTS ARE CANONICAL. A registration retry must be able to prove it
is the SAME request, and a later evaluation must be able to prove it resolved
exactly the version a human approved. Both need a digest that is a pure
function of content, so `normalize_version_manifest()` is applied before every
serialization: dependencies are sorted by path, supported inputs by name, and
numeric bounds are normalized to `float`, so two callers who pass the same
content in a different order (or `1` versus `1.0`) converge on one digest.
Serialization itself reuses `rtb.serialization.canonical_config_json` (compact,
key-sorted) rather than a second private implementation.

INTEGER BOUNDS STAY INTEGERS. An `integer` supported-input bound is never cast
to `float`, because a magnitude above 2**53 would collapse two distinct
declared bounds onto one canonical digest -- two different contracts sharing
one identity. An integral float spelling such as `99.0` still converges with
`99`; a `float` bound still refuses non-finite values.

WHERE THE DIGESTS LIVE. The persisted `manifest_json` embeds
`dependencies_sha256` and `supported_inputs_sha256` over the sub-documents it
contains, and migration 086 ties every stored hash column to the JSON column
it describes with a SQLite CHECK. So a row cannot disagree with itself, and a
row whose embedded key is MISSING fails closed (`json_type(...) IS ...` is
null-safe, where a plain `=` would have evaluated to NULL and passed).

ARTIFACT PUBLICATION ORDER. `StrategyLibrary.publish_version()` writes the
source bytes to the content-addressed store BEFORE the repository transaction.
The order is the contract: an interruption can therefore leave an
UNREFERENCED blob, but it can never leave a visible database row pointing at
bytes that were never written. The other direction is enforced too:
`StrategyLibraryRepository` is constructed WITH the artifact store, and
`register_version()` proves the blob exists and still hashes to the digest the
row records on both success paths -- a new version and a replay. So no public
path commits an authoritative version row without a verified blob behind it,
and `StrategyLibrary.publish_version()` is the only caller that has already
published the bytes. Recovery is the same check in the other direction:
`recover_version_source()` refuses a missing blob and refuses a blob whose
bytes no longer hash to the digest the row records.

A PUBLICATION THAT FAILS COMMITS NOTHING, and it does not hide what it left
behind either. The store's confinement rules -- a static symbolic-link/junction
rejection at every managed position plus the root and managed-directory
identity re-checks described on `StrategyLibraryArtifactStore` -- apply to every
operation, and a private temporary file the store cannot remove fails the
publication with `StrategyLibraryArtifactPublicationError` naming that file
rather than being suppressed. So "no private temporary file survives a
successful publish" is a proven statement, while an INTERRUPTED publish (a
crashed process) can still leave an unreferenced private temporary file, which
is never deleted automatically.

NOTHING HERE DELETES. There is no delete method anywhere in this module, and
`StrategyLibraryArtifactStore` removes only its own private temporary file
when a publish fails. Published blobs, versions and evaluation links are
history, and history is never cleaned up automatically.

MIGRATION 087 ADDS TWO MORE APPEND-ONLY RECORDS, and this module is their
only SQL surface:

- `LibraryRegistrationPendingRecord` -- a native authorship whose
  publication metadata is not user-confirmed yet. Resolution is DERIVED,
  never written: a pending item is complete when a version carrying the
  same `provenance_sha256` exists.
- `LibraryTechnicalEvidenceRecord` -- one OBSERVED native check result
  (compile/static/smoke/semantic) bound to the exact provenance chain it
  was observed against. It is a HISTORY, not a single row per check kind:
  the current state is the highest-rowid row for `(version, kind)`, so a
  newer observation replaces an older one as that current state. A newer
  row does not by itself complete anything -- what a state means for reuse
  is decided by the service, never by the mere presence of a later row, and
  it is the SERVICE that decides a `passed` smoke row is a qualification.
  The smoke check's observation comes from migration 089's native receipt:
  the smoke run records the result it actually observed, bound to the source,
  the binary and the compile receipt it executed against, and a candidate
  lifecycle transition -- which carries no digest of anything -- is never a
  substitute for one.

Neither table grants or infers anything: a `passed` smoke row is a
recorded observation, never a market approval, and `versions_for_provenance()`
exists so a later session can find the version a re-derived chain names
without trusting a caller's spelling of it.

MIGRATION 088 ADDS ONE MORE, and it is the replay authority for the ONE
native observation that cannot be re-derived:

- `LibrarySemanticAttestationRecord` -- the semantic verdict the native
  mint observed, keyed by the provenance chain. It is written by the
  post-mint projection BEFORE any publication metadata is validated, so a
  projection that fails on malformed metadata still leaves the verdict
  durable and the retry is "publish/link again" rather than "mint again".
  A column on the pending record could NOT serve this purpose, because in
  that failure there is no pending row yet.

LAYERING. Imports `rtb.serialization` (a leaf), `rtb.storage.db` and
`rtb.storage.errors` only -- never `rtb.tester`, `rtb.flow` or `rtb.campaign`.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import math
import os
import re
import secrets
import sqlite3
import stat
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from rtb.serialization import canonical_config_json
from rtb.storage.db import transaction
from rtb.storage.errors import StorageError

__all__ = [
    "LIBRARY_CHECK_KINDS",
    "LIBRARY_CHECK_STATES",
    "LIBRARY_INPUT_KINDS",
    "LibraryDependency",
    "LibraryDependencyManifest",
    "LibraryEvaluationLinkRecord",
    "LibraryNativeSmokeReceiptRecord",
    "LibraryRegistrationPendingRecord",
    "LibrarySemanticAttestationRecord",
    "LibraryStrategyRecord",
    "LibraryTechnicalEvidenceRecord",
    "LibrarySupportedInput",
    "LibraryVersionManifest",
    "LibraryVersionRecord",
    "PublishedVersion",
    "RegisteredEvaluationLink",
    "RegisteredNativeSmokeReceipt",
    "RegisteredPendingRegistration",
    "RegisteredSemanticAttestation",
    "RegisteredStrategy",
    "RegisteredTechnicalEvidence",
    "RegisteredVersion",
    "StrategyLibrary",
    "StrategyLibraryArtifactIntegrityError",
    "StrategyLibraryArtifactMissingError",
    "StrategyLibraryArtifactPublicationError",
    "StrategyLibraryArtifactStore",
    "StrategyLibraryConflictError",
    "StrategyLibraryContractError",
    "StrategyLibraryError",
    "StrategyLibraryIntegrityError",
    "StrategyLibraryNotFoundError",
    "StrategyLibraryPendingReuseRepository",
    "StrategyLibraryPublicationRepository",
    "StrategyLibraryRepository",
    "VersionManifestPayload",
    "build_version_manifest",
    "canonical_object_json",
    "normalize_version_manifest",
    "sha256_hex",
    "version_manifest_payload",
    "version_manifest_sha256",
]


# --- Typed errors ---------------------------------------------------------
#
# These live here rather than in `rtb.storage.errors` because this work unit's
# edit surface is the library module itself; the base class is the shared
# `StorageError`, so `except StorageError` covers them exactly like every other
# storage failure. `StrategyLibraryError` is the module's own root, so a caller
# can catch the library's failures without also catching unrelated storage ones.


class StrategyLibraryError(StorageError):
    """Base class for every typed failure raised by `rtb.storage.strategy_library`."""


class StrategyLibraryNotFoundError(StrategyLibraryError):
    """A requested library strategy, version or evaluation link does not exist."""


class StrategyLibraryContractError(StrategyLibraryError):
    """A caller-supplied contract value is malformed or internally inconsistent.

    Raised BEFORE any artifact is published and before any row is written, so a
    refused contract never leaves a partial library entry behind.
    """


class StrategyLibraryConflictError(StrategyLibraryError):
    """An identity is already bound to different immutable content.

    The two shapes this covers are the ones the plan calls out: the same
    registration request replaying a DIFFERENT manifest, and a `version_id`
    already bound to another registration request.
    """


class StrategyLibraryIntegrityError(StrategyLibraryError):
    """A persisted row disagrees with its own recorded canonical hashes.

    Read-only detection: a stored row is re-derived and re-hashed on every
    read, and a mismatch is refused rather than returned as a trusted record.
    Migration 086's write-once triggers make this unreachable through the
    sanctioned writers; it exists for a database that was altered underneath
    this codebase.
    """


class StrategyLibraryArtifactMissingError(StrategyLibraryError):
    """The content-addressed source blob a version records is absent."""


class StrategyLibraryArtifactIntegrityError(StrategyLibraryError):
    """A source blob's bytes no longer hash to the digest they are stored under.

    Also raised when the managed artifact store itself is redirected: a
    symbolic link at the managed directory or at a blob, a managed component
    that changed identity during an operation, or a blob whose opened
    descriptor is not the file the path names.
    """


class StrategyLibraryArtifactPublicationError(StrategyLibraryError):
    """Publishing source bytes failed in a way the caller must see.

    Raised when a private temporary file cannot be created, and when it cannot
    be REMOVED -- a publish either leaves no private temporary file behind or
    fails loudly here naming its exact path, so no caller can be told that
    publication succeeded while contradicting that guarantee.
    """


# --- Canonical digests ----------------------------------------------------

_SHA256_HEX = re.compile(r"[0-9a-f]{64}\Z")
_TIMESTAMP_UTC = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\Z")
_DRIVE_PREFIX = re.compile(r"[A-Za-z]:")
_MANIFEST_KEYS = frozenset(
    {
        "dependencies",
        "dependencies_sha256",
        "description",
        "library_strategy_id",
        "manifest_version",
        "provenance_sha256",
        "source_sha256",
        "supported_inputs",
        "supported_inputs_sha256",
        "version_id",
    }
)
_DEPENDENCY_KEYS = frozenset({"path", "sha256"})
_DEPENDENCY_MANIFEST_KEYS = frozenset({"dependencies", "kernel_version"})
_SUPPORTED_INPUT_KEYS = frozenset({"kind", "maximum", "minimum", "name", "required"})

_MANIFEST_VERSION = 1

# Bounded retry budgets. Each is a small, explicit number rather than a loop
# that waits for a filesystem condition to clear: the Windows failures these
# absorb (a sharing violation while another thread replaces or reads the same
# artefact) clear in milliseconds or not at all, and "not at all" must fail
# closed rather than hang.
_RENAME_ATTEMPTS = 5
_RENAME_BACKOFF_SECONDS = 0.05
_READ_ATTEMPTS = 5
_READ_BACKOFF_SECONDS = 0.05
_CLEANUP_ATTEMPTS = 5
_CLEANUP_BACKOFF_SECONDS = 0.05
_CREATE_ATTEMPTS = 8
_READ_CHUNK_BYTES = 1 << 20

# No-follow primitives, used WHERE THE PLATFORM DEFINES THEM. Windows defines
# neither `O_NOFOLLOW` nor directory-fd support (measured: `os.supports_dir_fd
# == set()`), so there these flags vanish and confinement rests on the explicit
# symbolic-link rejection plus the `st_dev`/`st_ino` identity comparisons --
# which is a real check on Windows, where a link and its target report
# different `st_ino` values. On POSIX, `O_NOFOLLOW` makes the open itself fail
# on a link rather than merely detecting one afterwards.
_NOFOLLOW_FLAG = getattr(os, "O_NOFOLLOW", 0)
_READ_FLAGS = os.O_RDONLY | getattr(os, "O_BINARY", 0)
_WRITE_FLAGS = os.O_WRONLY | getattr(os, "O_BINARY", 0)
_CREATE_FLAGS = (
    os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
)

LIBRARY_INPUT_KINDS: tuple[str, ...] = ("boolean", "float", "integer", "string")
"""The closed set of supported-input kinds. Codebase-owned on purpose: an
author picks a member, never a shape, so a stored contract cannot widen itself.
`minimum`/`maximum` are meaningful for `integer`/`float` only."""

LIBRARY_CHECK_KINDS: tuple[str, ...] = ("compile", "static", "smoke", "semantic")
"""The four native checks a reusable version's technical evidence describes.
Canonical ORDER is part of the contract: every projection walks this tuple, so
a fifth check added here appears in every payload rather than in whichever
report happened to enumerate it by hand."""

LIBRARY_CHECK_STATES: tuple[str, ...] = (
    "passed",
    "failed",
    "stale",
    "missing",
    "unavailable",
)
"""The closed set of observed states, and the distinctions are load-bearing:

- `passed` / `failed` -- a check ran and returned a verdict.
- `stale` -- an observation exists but does NOT belong to this provenance
  chain (a different source or binary), so it can never qualify it.
- `missing` -- not observed yet, and observable later by a matching run.
- `unavailable` -- no basis exists to conclude the check: the chain has no
  subject-bound observation at all, OR the newest run over these exact
  artifacts has a durable claim and no durable result (its retrieval or its
  persistence failed), so no earlier reading may be presented as the current
  one. The first case cannot be completed; the second can, by a later run over
  the same artifacts.

`missing` and `unavailable` are deliberately distinct: a version parked on
the first can still be completed, and one parked on the second cannot.
"""


def sha256_hex(data: bytes) -> str:
    """The lowercase hexadecimal SHA-256 digest of `data`."""
    return hashlib.sha256(data).hexdigest()


def _require_sha256(value: object, *, field: str) -> str:
    if not isinstance(value, str) or _SHA256_HEX.fullmatch(value) is None:
        raise StrategyLibraryContractError(
            f"{field} must be a lowercase hexadecimal SHA-256 digest (64 characters)"
        )
    return value


def _require_text(value: object, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StrategyLibraryContractError(f"{field} must be a non-empty string")
    return value


def _require_identifier(value: object, *, field: str) -> str:
    """A public library identity: non-empty ASCII with no path separators.

    Deliberately NARROWER than `rtb.identifiers.validate_identifier()` and
    deliberately not a substitute for it: the date-first naming rule is applied
    by the caller that mints an identifier, while this check exists because a
    library identity is echoed into stored JSON and (later) into API routes, so
    whitespace, a path separator or non-ASCII text must never become part of
    one.
    """
    text = _require_text(value, field=field)
    if not text.isascii():
        raise StrategyLibraryContractError(f"{field} must be ASCII")
    if "/" in text or "\\" in text or any(character.isspace() for character in text):
        raise StrategyLibraryContractError(
            f"{field} must not contain whitespace or a path separator"
        )
    return text


def _require_timestamp_utc(value: object, *, field: str) -> str:
    if not isinstance(value, str) or _TIMESTAMP_UTC.fullmatch(value) is None:
        raise StrategyLibraryContractError(
            f"{field} must be a UTC timestamp like 2026-09-23T00:00:00Z"
        )
    return value


def _require_relative_path(value: object, *, field: str) -> str:
    text = _require_text(value, field=field)
    if text.startswith("/") or text.startswith("\\") or _DRIVE_PREFIX.match(text):
        raise StrategyLibraryContractError(f"{field} must be a relative path")
    parts = re.split(r"[\\/]", text)
    if any(part in ("", ".", "..") for part in parts):
        raise StrategyLibraryContractError(
            f"{field} must be a relative path without empty, '.' or '..' segments"
        )
    return text


def canonical_object_json(value: object, *, field: str) -> str:
    """The canonical JSON document of a caller-supplied mapping.

    Sorted keys, no insignificant whitespace, and `allow_nan=False` -- which
    makes a non-finite value an explicit refusal rather than a silently
    coerced `null` (`rtb.serialization.sanitize_non_finite` rewrites NaN to
    `None`, and an effective-input record that quietly lost a bound would be a
    false statement about what an evaluation ran with). Non-string keys are
    refused for the same reason: `json.dumps` would coerce them, and two
    distinct mappings could then serialize identically.
    """
    if not isinstance(value, Mapping):
        raise StrategyLibraryContractError(f"{field} must be a JSON object")
    for key in value:
        if not isinstance(key, str):
            raise StrategyLibraryContractError(f"{field} keys must be strings")
    try:
        return json.dumps(dict(value), sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise StrategyLibraryContractError(
            f"{field} is not canonically JSON-serializable: {exc}"
        ) from exc


# --- Typed immutable contracts --------------------------------------------


@dataclass(frozen=True, slots=True)
class LibraryDependency:
    """One included kernel file: its relative path and its own digest."""

    path: str
    sha256: str


@dataclass(frozen=True, slots=True)
class LibraryDependencyManifest:
    """The complete dependency set a version was built against.

    Version TEXT alone is insufficient (the plan says so explicitly), which is
    why every included file carries its own digest and the whole set is pinned
    as one canonical document.
    """

    kernel_version: str
    dependencies: tuple[LibraryDependency, ...]


@dataclass(frozen=True, slots=True)
class LibrarySupportedInput:
    """One input a version's contract exposes to a caller.

    Typed and reviewed on purpose: an `input` found in source is not
    automatically a supported parameter, and changing what a version supports
    requires a new version rather than a silent redefinition.
    """

    name: str
    kind: str
    required: bool
    minimum: int | float | None = None
    maximum: int | float | None = None


@dataclass(frozen=True, slots=True)
class LibraryVersionManifest:
    """The complete immutable payload of one library version.

    Its canonical digest is the identity a retry compares and a later
    evaluation pins. `provenance_sha256` is the digest of the trusted native
    provenance this version was recovered from -- a digest only, since the
    provenance document itself already lives in native storage.
    """

    library_strategy_id: str
    version_id: str
    description: str
    source_sha256: str
    dependencies: LibraryDependencyManifest
    supported_inputs: tuple[LibrarySupportedInput, ...]
    provenance_sha256: str | None = None
    authored_revision_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class LibraryStrategyRecord:
    """One persisted `strategy_library_strategies` row."""

    id: int
    library_strategy_id: str
    name: str
    description: str
    created_at_utc: str


@dataclass(frozen=True, slots=True)
class LibraryVersionRecord:
    """One persisted `strategy_library_versions` row.

    Every stored canonical string and digest is re-derived and re-checked
    before this record is constructed, and the parsed `manifest` is carried
    alongside them so a caller never has to re-parse a document this module
    already validated.
    """

    id: int
    version_id: str
    library_strategy_id: str
    registration_request_id: str
    description: str
    source_sha256: str
    dependencies_json: str
    dependencies_sha256: str
    supported_inputs_json: str
    supported_inputs_sha256: str
    provenance_sha256: str | None
    manifest_json: str
    manifest_sha256: str
    created_at_utc: str
    manifest: LibraryVersionManifest


@dataclass(frozen=True, slots=True)
class LibraryEvaluationLinkRecord:
    """One persisted `strategy_library_evaluation_links` row.

    The native identities are nullable because an evaluation may be recorded
    before a candidate exists, and they are REFERENCES only -- a library link
    never writes to a native table.
    """

    id: int
    evaluation_link_id: str
    version_id: str
    manifest_sha256: str
    campaign_id: int | None
    design_id: str | None
    candidate_id: int | None
    symbol: str | None
    timeframe: str | None
    effective_inputs_json: str
    effective_inputs_sha256: str
    native_result_reference: str | None
    created_at_utc: str


@dataclass(frozen=True, slots=True)
class RegisteredStrategy:
    """`register_strategy()`'s outcome: the row, and whether this call created it."""

    strategy: LibraryStrategyRecord
    created: bool


@dataclass(frozen=True, slots=True)
class RegisteredVersion:
    """`register_version()`'s outcome: the row, and whether this call created it.

    `created is False` is a replay: the same registration request with the same
    manifest already converged onto this exact version.
    """

    version: LibraryVersionRecord
    created: bool


@dataclass(frozen=True, slots=True)
class RegisteredEvaluationLink:
    """`register_evaluation_link()`'s outcome."""

    link: LibraryEvaluationLinkRecord
    created: bool


@dataclass(frozen=True, slots=True)
class PublishedVersion:
    """`StrategyLibrary.publish_version()`'s outcome, including the blob digest."""

    version: LibraryVersionRecord
    created: bool
    source_sha256: str


@dataclass(frozen=True, slots=True)
class LibraryRegistrationPendingRecord:
    """One persisted `strategy_library_registration_pending` row.

    The row records that an authorship was resolved and its EXACT provenance
    digest computed -- only the human publication metadata was missing -- so a
    later session completes the same item instead of re-deriving a different
    one. Completion is not a column: it is the existence of a
    `strategy_library_versions` row carrying this `provenance_sha256`.
    """

    id: int
    pending_id: str
    library_strategy_id: str
    design_id: str
    campaign_id: str
    candidate_id: str
    provenance_sha256: str
    authored_source_sha256: str
    missing_metadata_json: str
    missing_metadata_sha256: str
    reason: str
    created_at_utc: str

    @property
    def missing_metadata(self) -> tuple[str, ...]:
        """The user-confirmed fields this item is still waiting for."""
        return tuple(json.loads(self.missing_metadata_json))


@dataclass(frozen=True, slots=True)
class LibrarySemanticAttestationRecord:
    """One persisted `strategy_library_native_semantic_attestations` row.

    The DURABLE replay authority for the one native observation a later
    session cannot re-obtain without spending another diagnostic backtest.
    `provenance_sha256` names the chain the verdict was observed for, and the
    attestation is an exact document -- never a caller's restatement of a
    verdict -- because it is only ever written from the observation the
    native mint boundary reports.

    `attestation_json` is re-checked against `attestation_sha256` (and against
    `observed_at_utc`) before this record is constructed, so a row cannot
    disagree with itself.
    """

    id: int
    provenance_sha256: str
    design_id: str
    campaign_id: str
    candidate_id: str
    attestation_json: str
    attestation_sha256: str
    observed_at_utc: str
    recorded_at_utc: str

    @property
    def document(self) -> Mapping[str, Any]:
        """The parsed observation document this row pins."""
        parsed = json.loads(self.attestation_json)
        if not isinstance(parsed, dict):
            raise StrategyLibraryIntegrityError(
                f"strategy library native semantic attestation for provenance "
                f"{self.provenance_sha256!r} is not a JSON object"
            )
        return parsed


@dataclass(frozen=True, slots=True)
class RegisteredSemanticAttestation:
    """`register_native_semantic_attestation()`'s outcome.

    `created is False` is a replay: the same chain already carried this exact
    observation. A different observation for the same chain is refused, never
    applied -- the row is immutable history like every other record here.
    """

    attestation: LibrarySemanticAttestationRecord
    created: bool


@dataclass(frozen=True, slots=True)
class LibraryTechnicalEvidenceRecord:
    """One persisted `strategy_library_technical_evidence` row.

    `provenance_sha256` is the chain digest the observation belongs to, and
    migration 087 ties it to the version structurally -- an evidence row can
    only name a version whose recorded provenance digest equals its own. That
    is what makes "matching evidence" checkable rather than asserted.

    `subject_source_sha256` / `subject_ex5_sha256` are what the observation was
    actually taken against; they are `None` only for `missing`/`unavailable`,
    which describe the absence of a run rather than its subject.
    """

    id: int
    evidence_id: str
    version_id: str
    provenance_sha256: str
    check_kind: str
    state: str
    subject_source_sha256: str | None
    subject_ex5_sha256: str | None
    design_id: str
    campaign_id: str
    candidate_id: str
    context_json: str
    context_sha256: str
    detail_json: str
    detail_sha256: str
    observed_at_utc: str
    recorded_at_utc: str


@dataclass(frozen=True, slots=True)
class RegisteredPendingRegistration:
    """`register_pending_registration()`'s outcome, and whether it was new."""

    pending: LibraryRegistrationPendingRecord
    created: bool


@dataclass(frozen=True, slots=True)
class RegisteredTechnicalEvidence:
    """`register_technical_evidence()`'s outcome.

    `created is False` is a replay: the same evidence identity already named
    the same observation.
    """

    evidence: LibraryTechnicalEvidenceRecord
    created: bool


@dataclass(frozen=True, slots=True)
class LibraryNativeSmokeReceiptRecord:
    """One persisted `strategy_library_native_smoke_receipts` row.

    One PHASE of one native smoke run, bound to the artifacts the run was
    about. There is deliberately NO candidate column: the qualifying run
    happens before the mint, so a candidate would have to be invented. The link
    to a library version is made later, on the publication path, by matching
    the subject digests this row records.

    `phase` says which of the run's two durable facts the row is: `claimed` is
    written BEFORE the run executes and states no verdict (`passed`/`trades`
    are `None`), while `observed` carries the result the run actually
    returned. `run_identity` is the identity of the ACTUAL EXECUTION, so two
    runs that share a timestamp and a result are still two measurements.

    `passed` is stored as an integer by SQLite (the schema pins the JSON
    boolean and the column together) and is surfaced as a real `bool` here, so
    a caller cannot read `1` as a truthy non-boolean.
    """

    id: int
    smoke_receipt_id: str
    run_identity: str
    phase: str
    design_id: str
    campaign_row_id: int
    campaign_id: str
    strategy_id: str
    generation_attempt_id: str | None
    subject_source_sha256: str
    subject_ex5_sha256: str
    receipt_source_sha256: str
    receipt_ex5_sha256: str
    passed: bool | None
    trades: int | None
    receipt_json: str
    receipt_sha256: str
    observed_at_utc: str
    recorded_at_utc: str

    @property
    def is_claim(self) -> bool:
        """Whether this row is the run's pre-run claim rather than its result."""
        return self.phase == "claimed"

    @property
    def document(self) -> Mapping[str, Any]:
        """The parsed observation document this row pins."""
        parsed = json.loads(self.receipt_json)
        if not isinstance(parsed, dict):
            raise StrategyLibraryIntegrityError(
                f"strategy library native smoke receipt {self.smoke_receipt_id!r} is not a "
                "JSON object"
            )
        return parsed


@dataclass(frozen=True, slots=True)
class RegisteredNativeSmokeReceipt:
    """`register_native_smoke_receipt()`/`register_native_smoke_claim()`'s outcome.

    `created is False` is a replay: the same run already carried this exact
    record for this phase, which is what makes a retried publication converge
    instead of appending a duplicate every time.
    """

    receipt: LibraryNativeSmokeReceiptRecord
    created: bool


@dataclass(frozen=True, slots=True)
class VersionManifestPayload:
    """Every canonical string and digest derived from one normalized manifest.

    One value carries them all so the INSERT and the read-back validation share
    a single derivation: two code paths that computed the digests separately
    could disagree, and the disagreement would be found only by a reader.
    """

    manifest_json: str
    manifest_sha256: str
    dependencies_json: str
    dependencies_sha256: str
    supported_inputs_json: str
    supported_inputs_sha256: str


# --- Manifest normalization ----------------------------------------------


def _normalized_bound(value: object, *, kind: str, field: str) -> int | float | None:
    """Validate one declared bound, preserving integer precision exactly.

    An `integer` bound stays a Python `int` all the way through normalization,
    canonical serialization and read-back. That is not cosmetic: converting a
    magnitude above 2**53 to `float` would silently collapse two distinct
    declared bounds (say 9007199254740993 and 9007199254740995) onto ONE
    canonical digest, so two different contracts would share an identity. A
    caller may still spell an integer bound as an integral FLOAT (`99.0`), which
    is converted exactly; the loss is the caller's if the float itself was
    already unrepresentable.
    """
    if value is None:
        return None
    if kind not in ("integer", "float"):
        raise StrategyLibraryContractError(
            f"supported input {field} is only meaningful for an 'integer' or 'float' kind"
        )
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise StrategyLibraryContractError(f"supported input {field} must be a finite number")
    if kind == "integer":
        if isinstance(value, int):
            return value
        if not math.isfinite(value):
            raise StrategyLibraryContractError(f"supported input {field} must be finite")
        if not float(value).is_integer():
            raise StrategyLibraryContractError(
                f"supported input {field} must be an integer for an 'integer' kind"
            )
        return int(value)
    if isinstance(value, int):
        # A float-kind bound IS a float by contract, so an integer spelling of
        # it normalizes to the same float `1.0` would produce.
        try:
            return float(value)
        except OverflowError as exc:
            raise StrategyLibraryContractError(f"supported input {field} must be finite") from exc
    if not math.isfinite(value):
        raise StrategyLibraryContractError(f"supported input {field} must be finite")
    return value


def _normalized_input(item: object) -> LibrarySupportedInput:
    if not isinstance(item, LibrarySupportedInput):
        raise StrategyLibraryContractError("supported inputs must be LibrarySupportedInput values")
    name = _require_identifier(item.name, field="supported input name")
    if item.kind not in LIBRARY_INPUT_KINDS:
        raise StrategyLibraryContractError(
            f"supported input {name!r} declares kind {item.kind!r}; "
            f"expected one of {', '.join(LIBRARY_INPUT_KINDS)}"
        )
    if not isinstance(item.required, bool):
        raise StrategyLibraryContractError(
            f"supported input {name!r} must declare required as a boolean"
        )
    minimum = _normalized_bound(item.minimum, kind=item.kind, field=f"{name}.minimum")
    maximum = _normalized_bound(item.maximum, kind=item.kind, field=f"{name}.maximum")
    if minimum is not None and maximum is not None and minimum > maximum:
        raise StrategyLibraryContractError(
            f"supported input {name!r} declares minimum above its maximum"
        )
    return LibrarySupportedInput(
        name=name, kind=item.kind, required=item.required, minimum=minimum, maximum=maximum
    )


def _normalized_dependency(dependency: object) -> LibraryDependency:
    if not isinstance(dependency, LibraryDependency):
        raise StrategyLibraryContractError("dependencies must be LibraryDependency values")
    return LibraryDependency(
        path=_require_relative_path(dependency.path, field="dependency path"),
        sha256=_require_sha256(dependency.sha256, field="dependency sha256"),
    )


def normalize_version_manifest(manifest: object) -> LibraryVersionManifest:
    """Validate and canonicalize one version manifest.

    The returned value is the ONLY form this module ever hashes or persists:
    dependencies sorted by path, supported inputs sorted by name, numeric
    bounds normalized to `float`, and every identity/digest checked. Two
    callers passing the same content converge on one digest regardless of the
    order they listed it in; two callers passing genuinely different content
    can never collide.
    """
    if not isinstance(manifest, LibraryVersionManifest):
        raise StrategyLibraryContractError("manifest must be a LibraryVersionManifest")
    dependencies = manifest.dependencies
    if not isinstance(dependencies, LibraryDependencyManifest):
        raise StrategyLibraryContractError(
            "manifest.dependencies must be a LibraryDependencyManifest"
        )
    kernel_version = _require_text(dependencies.kernel_version, field="kernel_version")
    if isinstance(dependencies.dependencies, (str, bytes)):
        raise StrategyLibraryContractError("dependencies must be a sequence of LibraryDependency")
    ordered = tuple(
        sorted(
            (_normalized_dependency(item) for item in dependencies.dependencies),
            key=lambda item: item.path,
        )
    )
    paths = [item.path for item in ordered]
    if len(set(paths)) != len(paths):
        raise StrategyLibraryContractError("a dependency path may appear only once")
    if isinstance(manifest.supported_inputs, (str, bytes)):
        raise StrategyLibraryContractError("supported_inputs must be a sequence")
    inputs = tuple(
        sorted(
            (_normalized_input(item) for item in manifest.supported_inputs),
            key=lambda item: item.name,
        )
    )
    names = [item.name for item in inputs]
    if len(set(names)) != len(names):
        raise StrategyLibraryContractError("a supported input name may appear only once")
    provenance = manifest.provenance_sha256
    return LibraryVersionManifest(
        library_strategy_id=_require_identifier(
            manifest.library_strategy_id, field="library_strategy_id"
        ),
        version_id=_require_identifier(manifest.version_id, field="version_id"),
        description=_require_text(manifest.description, field="description"),
        source_sha256=_require_sha256(manifest.source_sha256, field="source_sha256"),
        dependencies=LibraryDependencyManifest(
            kernel_version=kernel_version, dependencies=ordered
        ),
        supported_inputs=inputs,
        provenance_sha256=(
            None if provenance is None else _require_sha256(provenance, field="provenance_sha256")
        ),
        authored_revision_sha256=(
            None if manifest.authored_revision_sha256 is None else _require_sha256(
                manifest.authored_revision_sha256, field="authored_revision_sha256")
        ),
    )


def build_version_manifest(
    *,
    library_strategy_id: str,
    version_id: str,
    description: str,
    source_sha256: str,
    dependencies: LibraryDependencyManifest,
    supported_inputs: tuple[LibrarySupportedInput, ...],
    provenance_sha256: str | None = None,
    authored_revision_sha256: str | None = None,
) -> LibraryVersionManifest:
    """Build the normalized manifest, so a caller can compute its digest first.

    A caller that must decide whether a registration is a retry needs the
    digest BEFORE it calls the repository; this is the sanctioned way to obtain
    a manifest whose `version_manifest_sha256()` is the same value the
    repository will store.
    """
    return normalize_version_manifest(
        LibraryVersionManifest(
            library_strategy_id=library_strategy_id,
            version_id=version_id,
            description=description,
            source_sha256=source_sha256,
            dependencies=dependencies,
            supported_inputs=supported_inputs,
            provenance_sha256=provenance_sha256,
            authored_revision_sha256=authored_revision_sha256,
        )
    )


def _supported_inputs_json(inputs: tuple[LibrarySupportedInput, ...]) -> str:
    """The canonical document of a supported-input contract (an array)."""
    return json.dumps(
        [
            {
                "kind": item.kind,
                "maximum": item.maximum,
                "minimum": item.minimum,
                "name": item.name,
                "required": item.required,
            }
            for item in inputs
        ],
        sort_keys=True,
        separators=(",", ":"),
    )


def version_manifest_payload(manifest: object) -> VersionManifestPayload:
    """Derive every stored canonical string and digest from one manifest.

    `manifest_json` embeds the dependency and supported-input digests, so the
    manifest digest transitively pins both sub-contracts and migration 086 can
    tie each stored hash column to the manifest it came from.
    """
    normalized = normalize_version_manifest(manifest)
    dependencies_json = canonical_config_json(normalized.dependencies)
    supported_inputs_json = _supported_inputs_json(normalized.supported_inputs)
    document = {
        "dependencies": json.loads(dependencies_json),
        "dependencies_sha256": sha256_hex(dependencies_json.encode()),
        "description": normalized.description,
        "library_strategy_id": normalized.library_strategy_id,
        "manifest_version": _MANIFEST_VERSION,
        "provenance_sha256": normalized.provenance_sha256,
        "source_sha256": normalized.source_sha256,
        "supported_inputs": json.loads(supported_inputs_json),
        "supported_inputs_sha256": sha256_hex(supported_inputs_json.encode()),
        "version_id": normalized.version_id,
    }
    if normalized.authored_revision_sha256 is not None:
        document["authored_revision_sha256"] = normalized.authored_revision_sha256
    manifest_json = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return VersionManifestPayload(
        manifest_json=manifest_json,
        manifest_sha256=sha256_hex(manifest_json.encode()),
        dependencies_json=dependencies_json,
        dependencies_sha256=document["dependencies_sha256"],
        supported_inputs_json=supported_inputs_json,
        supported_inputs_sha256=document["supported_inputs_sha256"],
    )


def version_manifest_sha256(manifest: object) -> str:
    """The canonical digest of a version manifest -- its reusable identity."""
    return version_manifest_payload(manifest).manifest_sha256


def _manifest_sha256_of_json(manifest_json: str) -> str:
    return sha256_hex(manifest_json.encode())


def _require_exact_keys(document: object, keys: frozenset[str], *, field: str) -> Mapping[str, Any]:
    if not isinstance(document, Mapping) or set(document) != set(keys):
        raise StrategyLibraryContractError(
            f"{field} must be a JSON object with exactly {sorted(keys)}"
        )
    return document


def _manifest_from_document(document: object) -> LibraryVersionManifest:
    """Rebuild a manifest from a stored document, refusing any extra or missing key."""
    expected = _MANIFEST_KEYS
    if isinstance(document, Mapping) and "authored_revision_sha256" in document:
        _require_sha256(document["authored_revision_sha256"], field="authored_revision_sha256")
        expected = expected | {"authored_revision_sha256"}
    keys = _require_exact_keys(document, expected, field="version manifest")
    if keys["manifest_version"] != _MANIFEST_VERSION:
        raise StrategyLibraryContractError(
            f"version manifest declares manifest_version {keys['manifest_version']!r}; "
            f"this codebase stores {_MANIFEST_VERSION}"
        )
    dependency_document = _require_exact_keys(
        keys["dependencies"], _DEPENDENCY_MANIFEST_KEYS, field="version manifest dependencies"
    )
    if not isinstance(dependency_document["dependencies"], list):
        raise StrategyLibraryContractError("version manifest dependencies must be a JSON array")
    dependencies = tuple(
        LibraryDependency(
            **_require_exact_keys(item, _DEPENDENCY_KEYS, field="manifest dependency")
        )
        for item in dependency_document["dependencies"]
    )
    if not isinstance(keys["supported_inputs"], list):
        raise StrategyLibraryContractError("version manifest supported_inputs must be a JSON array")
    supported_inputs = tuple(
        LibrarySupportedInput(
            **_require_exact_keys(item, _SUPPORTED_INPUT_KEYS, field="manifest supported input")
        )
        for item in keys["supported_inputs"]
    )
    return LibraryVersionManifest(
        library_strategy_id=keys["library_strategy_id"],
        version_id=keys["version_id"],
        description=keys["description"],
        source_sha256=keys["source_sha256"],
        dependencies=LibraryDependencyManifest(
            kernel_version=dependency_document["kernel_version"], dependencies=dependencies
        ),
        supported_inputs=supported_inputs,
        provenance_sha256=keys["provenance_sha256"],
        authored_revision_sha256=keys.get("authored_revision_sha256"),
    )


# --- Managed artifact storage ---------------------------------------------


def _fsync_directory(directory: Path) -> None:
    """Best-effort directory fsync, so an atomic rename survives a crash.

    POSIX allows fsync on a directory file descriptor; Windows does not, and
    the atomicity of `os.replace` itself is supplied by the platform. The
    failure is therefore suppressed rather than translated -- the rename has
    already happened and is not rolled back either way.
    """
    with contextlib.suppress(OSError, AttributeError):
        descriptor = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def _atomic_rename(source: Path, target: Path) -> None:
    """The ONE atomic-rename primitive this store uses.

    Factored out so the Windows replace/adopt behaviour can be exercised
    deterministically by a test instead of by racing real threads.
    """
    os.replace(source, target)


def _is_symlink_or_junction(path: object) -> bool:
    """A redirect sitting at `path` that would make it resolve elsewhere.

    A Windows junction redirects a directory exactly like a symbolic link, and
    NEITHER `Path.is_symlink()` NOR `os.path.islink()` sees one -- measured on
    this machine: for a real `mklink /J` junction both return `False` while
    `os.path.isjunction()` returns `True` and reads through it succeed. A
    junction also needs no elevated privilege to create, unlike a symlink, so it
    is the cheaper attack on this project's actual deployment platform.

    This is deliberately a LOCAL equivalent of
    `rtb.flow.workspace_paths._is_symlink_or_junction` rather than an import of
    it. `rtb.storage` sits BELOW `rtb.flow` in this codebase's layering, and
    reaching up would pull the whole authoring surface -- and, transitively,
    `rtb.tester` through `rtb.campaign` -- into every process that opens the
    storage layer, which is the same reason `rtb.serialization`,
    `rtb.reports_root` and `rtb.oos_metrics` exist as leaves. The body is three
    lines, so a second copy costs less than that dependency.

    `getattr` guards a platform where `os.path.isjunction` (added in Python
    3.12) does not exist; `posixpath.isjunction` returns `False`
    unconditionally, so this is a no-op off Windows, never a false positive.
    """
    text = str(path)
    if os.path.islink(text):
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction is not None and isjunction(text))


@dataclass(frozen=True, slots=True)
class _TrustedArtifactRoot:
    """The pinned identity of BOTH managed levels, at one instant.

    The root is pinned alongside the managed directory on purpose. If only the
    managed directory were pinned, renaming the real root aside and placing a
    redirect at the root path would move the SAME managed directory with it --
    its identity would still match, and the swap would be self-consistent. Two
    identities, captured and re-checked together, close that.
    """

    root: Path
    managed: Path
    root_identity: tuple[int, int]
    managed_identity: tuple[int, int]


class StrategyLibraryArtifactStore:
    """The managed, content-addressed root that holds library source bytes.

    The root is APPLICATION state, supplied once here and never by a caller of
    a repository method and never stored in a row. A blob lives at
    `<root>/sources/<sha256>` -- ONE flat level, deliberately: every extra
    directory level is another mutable path component that a redirect could
    take over, so the digest sharding an earlier revision used was removed.

    WHAT THIS GUARANTEES, stated exactly:

    1. STATIC CONFINEMENT. Every operation re-derives the managed directory and
       refuses a symbolic link OR a Windows junction at the root, at the
       managed directory and at the blob itself. A junction matters
       independently: `Path.is_symlink()`/`os.path.islink()` are BLIND to one
       (measured on the platform of record, where `mklink /J` also needs no
       elevated privilege), which is why `_is_symlink_or_junction()` is used at
       every one of those positions.
    2. SUSTAINED AND INTERLEAVED IDENTITY CHANGES ARE DETECTED. Both the ROOT's
       and the managed directory's `(st_dev, st_ino)` are captured when an
       operation opens them and re-checked immediately BEFORE and AFTER the
       work that operation performs, so a replacement that is in place at either
       check -- including the root-level swap that drags the same managed
       directory along with it -- fails closed rather than becoming a read or a
       write. A write is additionally pinned to the file created for it, and a
       read compares the descriptor it opened against the name it opened, so a
       substitution inside one operation cannot silently move those bytes to a
       different file: it either fails that comparison or fails the digest check
       below.
    3. CONTENT ADDRESSING IS THE LAST LINE. A blob is accepted only when its
       bytes hash to the digest that names it, so a substitution that survives
       every path check is still refused unless it is byte-identical -- and a
       byte-identical substitution has changed nothing.

    WHAT IT DOES NOT CLAIM. There is no descriptor-relative (open-by-directory)
    implementation here, so the rename, the creation and the reads are NOT
    claimed to be immune to a redirect that appears and disappears entirely
    between two checks; what saves that case is point 3, not atomicity. No
    ancestry above the configured root is validated -- the root itself is the
    application's choice, and its parentage is the application's
    responsibility.

    NO-FOLLOW PRIMITIVES ARE USED WHERE THE PLATFORM DEFINES THEM:
    `os.O_NOFOLLOW` is included in the open flags when it exists, `ELOOP` is
    translated to a redirect refusal, and creation uses `O_CREAT | O_EXCL`,
    which refuses an existing name (including a link or junction) on every
    platform. Windows defines neither `O_NOFOLLOW` nor directory-fd support --
    measured on the platform of record, `os.supports_dir_fd == set()` and
    `hasattr(os, "O_NOFOLLOW")` is False -- so there the fail-closed fallback is
    the explicit redirect rejection plus the identity comparisons, which are
    meaningful because Windows reports a distinct `st_ino` for a link or
    junction and for its target (also measured).

    A PUBLISH EITHER LEAVES NO PRIVATE TEMPORARY FILE BEHIND OR FAILS LOUDLY.
    Cleanup is retried over a bounded budget for the transient Windows sharing
    violation, and a private temporary file that cannot be removed raises
    `StrategyLibraryArtifactPublicationError` naming its exact path -- the claim
    is about what the code proves, never about what it suppressed.
    """

    _SOURCE_DIRECTORY = "sources"

    def __init__(self, root: str | Path) -> None:
        if not isinstance(root, (str, Path)):
            raise StrategyLibraryContractError(
                "the artifact root must be an application-selected filesystem path"
            )
        self._root = Path(root)

    @property
    def root(self) -> Path:
        """The application-selected root. No directory is created until a publish."""
        return self._root

    def source_path(self, source_sha256: str) -> Path:
        """The path of one blob, derived from its digest alone and validated.

        A digest is validated as 64 hexadecimal characters BEFORE it is used, so
        no caller value can introduce a path separator. This method never
        creates anything -- it is a derivation with the symbolic-link checks
        that can be made without opening the directory -- while the operations
        that touch bytes go through `_open_managed_directory()`.
        """
        digest = _require_sha256(source_sha256, field="source_sha256")
        directory = self._derived_directory()
        target = directory / digest
        self._reject_redirect(target, member="a managed source blob")
        return target

    def publish_source(self, data: bytes) -> str:
        """Content-address `data`, returning its digest.

        Order inside a publish is the whole safety story: a private temporary
        file created with `O_CREAT | O_EXCL` in the managed directory, the bytes
        written through that descriptor and `fsync`ed, the WRITTEN file re-read
        and re-hashed so a short or torn write is caught before publication,
        then an atomic rename onto the content-addressed name.

        Concurrent publishers of the same bytes race harmlessly, and that takes
        more than content addressing on Windows. There, a rename fails with
        `Access is denied` when ANOTHER publisher already put the name in place
        and a reader (this store's own verifying read, for instance) holds the
        destination open -- `MoveFileEx` with replace semantics needs delete
        access to the destination, and a plain read does not grant it. So a
        failed rename that finds the destination already present is not an
        error: the content-addressed name means the winner's file must BE these
        bytes, so the winner's file is verified and adopted, and our redundant
        temporary file is discarded. Only a destination that never appears is a
        real failure.
        """
        if not isinstance(data, bytes):
            raise StrategyLibraryContractError("source bytes must be bytes")
        if not data:
            raise StrategyLibraryContractError("source bytes are empty")
        digest = sha256_hex(data)
        trusted = self._open_managed_directory(create=True)
        directory = trusted.managed
        self._reject_redirect(directory / digest, member="a managed source blob")
        if (directory / digest).is_file():
            self._require_matching_digest(
                self._read_blob_bytes(directory, digest, member="the managed source blob"),
                digest,
                member="the managed source blob",
            )
            return digest
        temporary, temporary_identity = self._create_private_temporary(directory, digest)
        try:
            self._revalidate(trusted)
            self._write_private_bytes(temporary, temporary_identity, data)
            self._revalidate(trusted)
            self._require_matching_digest(
                self._read_blob_bytes(
                    directory, temporary.name, member="the private temporary source file"
                ),
                digest,
                member="the private temporary source file",
            )
            renamed = self._publish_temporary(
                directory, temporary, temporary_identity, digest
            )
        except BaseException as exc:
            try:
                self._discard_temporary(trusted, temporary, temporary_identity)
            except StrategyLibraryArtifactPublicationError as cleanup_error:
                # The cleanup failure is the more actionable fact, and the
                # original failure is preserved as its cause.
                raise cleanup_error from exc
            raise
        if not renamed:
            # A concurrent publisher won the race; our temporary file is
            # redundant, and a cleanup failure still fails the publication.
            self._discard_temporary(trusted, temporary, temporary_identity)
        self._revalidate(trusted)
        _fsync_directory(directory)
        return digest

    def load_source(self, source_sha256: str) -> bytes:
        """Read one blob back, refusing a missing, altered or redirected one.

        A digest proves byte identity and nothing else: this method is not a
        claim that a smoke test ran, that a strategy was approved, or that the
        bytes are portable to another market.
        """
        return self.verify_source(source_sha256)

    def verify_source(self, source_sha256: str) -> bytes:
        """Prove one blob exists, is not redirected, and still hashes to its own name.

        The same refusal `load_source()` performs, exposed separately because a
        caller that must only PROVE the artifact is present (the repository
        committing a version row, for example) has no use for the bytes.
        """
        digest = _require_sha256(source_sha256, field="source_sha256")
        trusted = self._open_managed_directory(create=False)
        self._revalidate(trusted)
        data = self._read_blob_bytes(
            trusted.managed, digest, member="the managed source blob"
        )
        self._revalidate(trusted)
        self._require_matching_digest(data, digest, member="the managed source blob")
        return data

    # -- trusted directory identity ---------------------------------------

    def _derived_directory(self) -> Path:
        """The managed directory path, with every link rule that needs no I/O check."""
        root = self._root
        if _is_symlink_or_junction(root):
            raise StrategyLibraryContractError(
                "the managed artifact root must not be a symbolic link or a Windows junction"
            )
        directory = root / self._SOURCE_DIRECTORY
        self._reject_redirect(directory, member="the managed source directory")
        return directory

    def _open_managed_directory(self, *, create: bool) -> _TrustedArtifactRoot:
        """Open the managed directory, pinning BOTH levels' identities.

        A symbolic link or Windows junction at the root, at the managed
        directory, or in place of the directory is refused; a root or directory
        that does not exist is refused unless creation was asked for. Creation
        is re-checked immediately afterwards, so a redirect that appeared during
        `mkdir` fails closed rather than becoming the directory this store
        writes through. The returned value carries the root's identity as well
        as the managed directory's, so a later `_revalidate()` can refuse a root
        replacement that dragged the same managed directory along with it.
        """
        root = self._root
        if _is_symlink_or_junction(root):
            raise StrategyLibraryContractError(
                "the managed artifact root must not be a symbolic link or a Windows junction"
            )
        if not root.exists():
            if not create:
                raise StrategyLibraryArtifactMissingError(
                    "the managed artifact root does not exist"
                )
            root.mkdir(parents=True, exist_ok=True)
            if _is_symlink_or_junction(root):
                raise StrategyLibraryContractError(
                    "the managed artifact root must not be a symbolic link or a Windows junction"
                )
        root_identity = self._directory_identity(root, member="the managed artifact root")
        directory = self._derived_directory()
        if not directory.exists():
            if not create:
                raise StrategyLibraryArtifactMissingError(
                    "the managed source directory does not exist"
                )
            try:
                os.mkdir(directory)
            except FileExistsError:
                # A concurrent publisher created it between the check above and
                # this call. That is harmless -- the redirect rules and the
                # identity capture below run against whatever is now on disk.
                pass
            self._reject_redirect(directory, member="the managed source directory")
        managed_identity = self._directory_identity(
            directory, member="the managed source directory"
        )
        trusted = _TrustedArtifactRoot(
            root=root,
            managed=directory,
            root_identity=root_identity,
            managed_identity=managed_identity,
        )
        self._revalidate(trusted)
        return trusted

    @staticmethod
    def _directory_identity(directory: Path, *, member: str) -> tuple[int, int]:
        """The trusted identity of one managed directory, read without following."""
        try:
            info = os.stat(directory, follow_symlinks=False)
        except OSError as exc:
            raise StrategyLibraryArtifactIntegrityError(
                f"{member} could not be inspected: {exc}"
            ) from exc
        if not stat.S_ISDIR(info.st_mode):
            raise StrategyLibraryArtifactIntegrityError(f"{member} is not a directory")
        return (info.st_dev, info.st_ino)

    def _revalidate(self, trusted: _TrustedArtifactRoot) -> None:
        """Re-check BOTH pinned identities immediately around an operation.

        Called before the work it guards and again after it, so a redirect or an
        identity change is detected even when it happens between the two checks
        rather than before both of them. Both levels are re-checked because a
        redirect at the root moves the managed directory with it: pinning only
        the managed directory would leave that swap self-consistent.
        """
        self._reject_redirect(trusted.root, member="the managed artifact root")
        if (
            self._directory_identity(trusted.root, member="the managed artifact root")
            != trusted.root_identity
        ):
            raise StrategyLibraryArtifactIntegrityError(
                "the managed artifact root changed identity during an artifact operation"
            )
        self._reject_redirect(trusted.managed, member="the managed source directory")
        if (
            self._directory_identity(trusted.managed, member="the managed source directory")
            != trusted.managed_identity
        ):
            raise StrategyLibraryArtifactIntegrityError(
                "the managed source directory changed identity during an artifact operation"
            )

    @staticmethod
    def _reject_redirect(path: Path, *, member: str) -> None:
        """Refuse a symbolic link OR a Windows junction at `path`."""
        if _is_symlink_or_junction(path):
            raise StrategyLibraryArtifactIntegrityError(
                f"{member} must not be a symbolic link or a Windows junction"
            )

    @staticmethod
    def _require_same_file(path: Path, identity: tuple[int, int], *, member: str) -> None:
        """Require `path` to still BE the file whose identity was captured earlier."""
        if _is_symlink_or_junction(path):
            raise StrategyLibraryArtifactIntegrityError(
                f"{member} must not be a symbolic link or a Windows junction"
            )
        try:
            named = os.stat(path, follow_symlinks=False)
        except OSError as exc:
            raise StrategyLibraryArtifactIntegrityError(
                f"{member} could not be inspected: {exc}"
            ) from exc
        if (named.st_dev, named.st_ino) != identity:
            raise StrategyLibraryArtifactIntegrityError(
                f"{member} changed identity during an artifact operation"
            )

    # -- private temporary files ------------------------------------------

    def _create_private_temporary(
        self, directory: Path, digest: str
    ) -> tuple[Path, tuple[int, int]]:
        """Create an empty private temporary file, returning its trusted identity.

        `O_CREAT | O_EXCL` is the creation-time no-follow guarantee: the name
        cannot already exist, so it cannot already be a symbolic link on any
        platform, and the identity captured from the descriptor is what every
        later step compares against.
        """
        for _ in range(_CREATE_ATTEMPTS):
            path = directory / f".{digest}.{secrets.token_hex(8)}.tmp"
            try:
                descriptor = os.open(path, _CREATE_FLAGS | _NOFOLLOW_FLAG, 0o600)
            except FileExistsError:
                continue
            except OSError as exc:
                raise StrategyLibraryArtifactPublicationError(
                    "a private temporary source file could not be created in the managed "
                    f"artifact directory: {exc}"
                ) from exc
            try:
                info = os.fstat(descriptor)
            finally:
                os.close(descriptor)
            return path, (info.st_dev, info.st_ino)
        raise StrategyLibraryArtifactPublicationError(
            "a unique private temporary source name could not be allocated"
        )

    def _write_private_bytes(
        self,
        temporary: Path,
        identity: tuple[int, int],
        data: bytes,
    ) -> None:
        """Write `data` through a descriptor pinned to the created temporary file."""
        try:
            descriptor = os.open(temporary, _WRITE_FLAGS | _NOFOLLOW_FLAG)
        except OSError as exc:
            raise StrategyLibraryArtifactPublicationError(
                f"the private temporary source file {temporary.name!r} could not be opened: {exc}"
            ) from exc
        try:
            opened = os.fstat(descriptor)
            if (opened.st_dev, opened.st_ino) != identity:
                raise StrategyLibraryArtifactIntegrityError(
                    "the private temporary source file changed identity before it was written"
                )
            written = 0
            while written < len(data):
                written += os.write(descriptor, data[written:])
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def _require_proven_temporary(
        self,
        trusted: _TrustedArtifactRoot,
        temporary: Path,
        identity: tuple[int, int],
    ) -> None:
        """Prove the pathname is still safe to delete through, or refuse.

        A proof taken once does not survive a retry: the whole point of the
        backoff below is that time passes between attempts, and any of that time
        can be used to swap a directory or replace the file at this pathname. So
        this runs at the TOP of every attempt, and a failure never becomes an
        unlink -- the pathname's ownership is no longer established, which makes
        a delete through it someone else's file.
        """
        try:
            self._revalidate(trusted)
            self._require_same_file(
                temporary, identity, member="the private temporary source file"
            )
        except StrategyLibraryError as confinement_error:
            raise StrategyLibraryArtifactPublicationError(
                f"the private temporary source file {temporary.name!r} could not be proven to "
                "still be the file this publication created inside the trusted managed "
                "directory, so nothing was removed through that path; an unreferenced private "
                f"temporary file may remain in the moved trusted directory: {temporary} "
                f"({confinement_error})"
            ) from confinement_error

    def _discard_temporary(
        self,
        trusted: _TrustedArtifactRoot,
        temporary: Path,
        identity: tuple[int, int],
    ) -> None:
        """Remove the private temporary file -- but ONLY through a proven path.

        An unlink is a DELETE, so the pathname it runs through must be
        re-established as trustworthy at the moment of EVERY attempt, not just
        the first: both pinned directory identities are re-checked (with the
        redirect rules) and the pathname must still name the exact file this
        publication created (the identity captured at creation), before each
        `unlink`. The bounded retry below therefore only absorbs the transient
        Windows sharing violation; a swap that lands during a backoff is caught
        by the next attempt's proof instead of being walked into.

        A failed proof does NOT fall back to unlinking anyway, and the failure
        message makes no claim that the current path is safe to use -- the bytes
        that path now reaches are not this publication's to delete.
        """
        last_error: OSError | None = None
        for attempt in range(_CLEANUP_ATTEMPTS):
            self._require_proven_temporary(trusted, temporary, identity)
            try:
                temporary.unlink()
                return
            except FileNotFoundError:
                return
            except PermissionError as exc:
                last_error = exc
                if attempt + 1 < _CLEANUP_ATTEMPTS:
                    time.sleep(_CLEANUP_BACKOFF_SECONDS)
            except OSError as exc:
                last_error = exc
                break
        raise StrategyLibraryArtifactPublicationError(
            f"the private temporary source file {temporary.name!r} could not be removed from the "
            f"managed artifact directory ({last_error}); publication is refused and no version "
            f"row was committed. That path was proven immediately before the last removal "
            f"attempt, which does not make it safe to reuse: re-verify it before it is used: "
            f"{temporary}"
        ) from last_error

    # -- publication --------------------------------------------------------

    def _publish_temporary(
        self,
        directory: Path,
        temporary: Path,
        identity: tuple[int, int],
        digest: str,
    ) -> bool:
        """Atomically rename the temporary file into place, or adopt a concurrent winner.

        Returns `True` when this call renamed the file into place, `False` when
        another publisher's identical file was adopted. The bounded retry exists
        for the narrow window in which a competing publisher has been observed
        but its file is not yet visible; the adopt path is what makes the
        ordinary Windows outcome (a failed rename while the winner's file is
        open for a verifying read) succeed instead of failing the caller.
        """
        target = directory / digest
        self._require_same_file(
            temporary, identity, member="the private temporary source file"
        )
        last_error: OSError | None = None
        for attempt in range(_RENAME_ATTEMPTS):
            try:
                _atomic_rename(temporary, target)
                return True
            except OSError as exc:
                last_error = exc
                if target.is_file():
                    self._require_matching_digest(
                        self._read_blob_bytes(
                            directory, digest, member="the managed source blob"
                        ),
                        digest,
                        member="the managed source blob",
                    )
                    return False
                if attempt + 1 < _RENAME_ATTEMPTS:
                    time.sleep(_RENAME_BACKOFF_SECONDS)
        if last_error is None:  # pragma: no cover - the loop exits only with an error
            raise StrategyLibraryArtifactPublicationError(
                f"the source blob for {digest} could not be published"
            )
        raise last_error

    # -- verified reads -----------------------------------------------------

    def _read_blob_bytes(self, directory: Path, name: str, *, member: str) -> bytes:
        """Read one managed name, never following a link, over a bounded retry.

        `PermissionError` is the transient Windows sharing violation a
        concurrent rename can cause even though the bytes are intact; a
        genuinely absent file fails immediately, so a missing blob is reported
        as missing rather than after a delay, and a read that never succeeds
        still fails closed.
        """
        last_error: OSError | None = None
        for attempt in range(_READ_ATTEMPTS):
            try:
                return self._read_blob_once(directory, name, member=member)
            except PermissionError as exc:
                last_error = exc
                if attempt + 1 < _READ_ATTEMPTS:
                    time.sleep(_READ_BACKOFF_SECONDS)
            except FileNotFoundError as exc:
                raise StrategyLibraryArtifactMissingError(
                    f"{member} is absent from the managed artifact directory: {exc}"
                ) from exc
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise StrategyLibraryArtifactIntegrityError(
                        f"{member} must not be a symbolic link"
                    ) from exc
                raise StrategyLibraryArtifactMissingError(
                    f"{member} could not be read: {exc}"
                ) from exc
        raise StrategyLibraryArtifactMissingError(
            f"{member} could not be read: {last_error}"
        )

    def _read_blob_once(self, directory: Path, name: str, *, member: str) -> bytes:
        """One read attempt: no-follow open, identity pin, then the bytes."""
        path = directory / name
        self._reject_redirect(path, member=member)
        descriptor = os.open(path, _READ_FLAGS | _NOFOLLOW_FLAG)
        try:
            opened = os.fstat(descriptor)
            named = os.stat(path, follow_symlinks=False)
            if (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino):
                raise StrategyLibraryArtifactIntegrityError(
                    f"{member} changed identity while it was being opened; refusing to read it"
                )
            chunks: list[bytes] = []
            while True:
                chunk = os.read(descriptor, _READ_CHUNK_BYTES)
                if not chunk:
                    break
                chunks.append(chunk)
        finally:
            os.close(descriptor)
        return b"".join(chunks)

    @staticmethod
    def _require_matching_digest(data: bytes, digest: str, *, member: str) -> None:
        if sha256_hex(data) != digest:
            raise StrategyLibraryArtifactIntegrityError(
                f"{member} stored for {digest} no longer hashes to its own name"
            )


_AUTHORITY_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")


class StrategyLibraryAuthorityObjectStore(StrategyLibraryArtifactStore):
    """Content-addressed durable authority objects (T4a), `<root>/authority-objects`.

    Exactly the source-blob store's guarantees (confinement, identity pins,
    atomic publish, content addressing) for the signed identity and snapshot
    documents of `rtb.strategy_library.authority`; only the directory differs.
    """

    _SOURCE_DIRECTORY = "authority-objects"


class StrategyLibraryAuthorityCommitStore(StrategyLibraryArtifactStore):
    """Exclusively created, NAMED commit records (T4a), `<root>/authority-commits`.

    A commit name is created at most once: the written and re-read private
    temporary file is hard-linked onto the name, which fails when the name
    exists (on every platform), so the commit becomes visible atomically and a
    second writer can neither replace it nor see a torn file. An existing equal
    file is a replay; an existing different file is a conflict, never replaced.
    """

    _SOURCE_DIRECTORY = "authority-commits"

    @staticmethod
    def _require_name(name: str) -> str:
        if not isinstance(name, str) or not _AUTHORITY_NAME.match(name):
            raise StrategyLibraryContractError(f"authority commit name {name!r} is malformed")
        return name

    def names(self) -> tuple[str, ...]:
        """Every commit name present, in no particular order (callers sort)."""
        directory = self._derived_directory()
        if not directory.exists():
            return ()
        trusted = self._open_managed_directory(create=False)
        names = tuple(
            name for name in os.listdir(trusted.managed)
            if _AUTHORITY_NAME.match(name) and not name.startswith(".")
        )
        self._revalidate(trusted)
        return names

    def read_named(self, name: str) -> bytes:
        trusted = self._open_managed_directory(create=False)
        data = self._read_blob_bytes(
            trusted.managed, self._require_name(name), member="an authority commit record"
        )
        self._revalidate(trusted)
        return data

    def publish_exclusive(self, name: str, data: bytes) -> bool:
        """Create `name` with `data` once; `True` if created, `False` if equal bytes existed."""
        self._require_name(name)
        if not isinstance(data, bytes) or not data:
            raise StrategyLibraryContractError("an authority commit record must be non-empty bytes")
        trusted = self._open_managed_directory(create=True)
        directory = trusted.managed
        target = directory / name
        self._reject_redirect(target, member="an authority commit record")
        temporary, identity = self._create_private_temporary(directory, sha256_hex(data))
        created = False
        try:
            self._revalidate(trusted)
            self._write_private_bytes(temporary, identity, data)
            self._revalidate(trusted)
            if self._read_blob_bytes(
                directory, temporary.name, member="the private temporary commit file"
            ) != data:
                raise StrategyLibraryArtifactIntegrityError(
                    "the private temporary commit file does not hold the bytes written"
                )
            self._require_same_file(
                temporary, identity, member="the private temporary commit file"
            )
            try:
                os.link(temporary, target)
                created = True
            except FileExistsError:
                created = False
        finally:
            self._discard_temporary(trusted, temporary, identity)
        if not created:
            existing = self._read_blob_bytes(
                directory, name, member="an existing authority commit record"
            )
            if existing != data:
                raise StrategyLibraryConflictError(
                    f"authority commit {name!r} already exists with other content; a commit "
                    "is never replaced"
                )
        self._revalidate(trusted)
        _fsync_directory(directory)
        return created


# --- Repository -----------------------------------------------------------

_STRATEGY_COLUMNS = "id, library_strategy_id, name, description, created_at_utc"
_VERSION_COLUMNS = (
    "id, version_id, library_strategy_id, registration_request_id, description, source_sha256, "
    "dependencies_json, dependencies_sha256, supported_inputs_json, supported_inputs_sha256, "
    "provenance_sha256, manifest_json, manifest_sha256, created_at_utc"
)
_LINK_COLUMNS = (
    "id, evaluation_link_id, version_id, manifest_sha256, campaign_id, design_id, candidate_id, "
    "symbol, timeframe, effective_inputs_json, effective_inputs_sha256, native_result_reference, "
    "created_at_utc"
)


def _strategy_record(row: tuple[Any, ...]) -> LibraryStrategyRecord:
    return LibraryStrategyRecord(*row)


def _version_record(row: tuple[Any, ...]) -> LibraryVersionRecord:
    """Validate a stored version row against its own recorded hashes.

    Read-back validation is not ceremony: the three digests a version carries
    are what every later evaluation trusts, so a row that no longer re-derives
    to them is refused instead of being returned as if it were intact. It is
    also the layer that refuses a manifest whose EMBEDDED dependency or
    supported-input document disagrees with the columns beside it -- a tie
    migration 086 deliberately leaves to Python rather than to a CHECK, for
    the reason recorded in that migration's own comment.
    """
    (
        row_id,
        version_id,
        library_strategy_id,
        registration_request_id,
        description,
        source_sha256,
        dependencies_json,
        dependencies_sha256,
        supported_inputs_json,
        supported_inputs_sha256,
        provenance_sha256,
        manifest_json,
        manifest_sha256,
        created_at_utc,
    ) = row
    if _manifest_sha256_of_json(manifest_json) != manifest_sha256:
        raise StrategyLibraryIntegrityError(
            f"strategy library version {version_id!r} records a manifest digest that does not "
            "match its own stored manifest JSON"
        )
    try:
        document = json.loads(manifest_json)
        manifest = _manifest_from_document(document)
        payload = version_manifest_payload(manifest)
    except (StrategyLibraryContractError, ValueError, TypeError) as exc:
        raise StrategyLibraryIntegrityError(
            f"strategy library version {version_id!r} records an unusable manifest: {exc}"
        ) from exc
    if (
        payload.manifest_json != manifest_json
        or payload.dependencies_json != dependencies_json
        or payload.dependencies_sha256 != dependencies_sha256
        or payload.supported_inputs_json != supported_inputs_json
        or payload.supported_inputs_sha256 != supported_inputs_sha256
        or manifest.source_sha256 != source_sha256
        or manifest.library_strategy_id != library_strategy_id
        or manifest.version_id != version_id
        or manifest.description != description
        or manifest.provenance_sha256 != provenance_sha256
    ):
        raise StrategyLibraryIntegrityError(
            f"strategy library version {version_id!r} disagrees with its own canonical digests"
        )
    return LibraryVersionRecord(
        id=row_id,
        version_id=version_id,
        library_strategy_id=library_strategy_id,
        registration_request_id=registration_request_id,
        description=description,
        source_sha256=source_sha256,
        dependencies_json=dependencies_json,
        dependencies_sha256=dependencies_sha256,
        supported_inputs_json=supported_inputs_json,
        supported_inputs_sha256=supported_inputs_sha256,
        provenance_sha256=provenance_sha256,
        manifest_json=manifest_json,
        manifest_sha256=manifest_sha256,
        created_at_utc=created_at_utc,
        manifest=manifest,
    )


def _link_record(row: tuple[Any, ...]) -> LibraryEvaluationLinkRecord:
    record = LibraryEvaluationLinkRecord(*row)
    if (
        sha256_hex(record.effective_inputs_json.encode())
        != record.effective_inputs_sha256
    ):
        raise StrategyLibraryIntegrityError(
            f"strategy library evaluation link {record.evaluation_link_id!r} disagrees with its "
            "own effective-input digest"
        )
    return record


def _require_matching_manifest(
    existing: LibraryVersionRecord, *, manifest_sha256: str, registration_request_id: str
) -> None:
    """Refuse a retry of one request identity that carries different content."""
    if existing.manifest_sha256 != manifest_sha256:
        raise StrategyLibraryConflictError(
            f"registration request {registration_request_id!r} already produced version "
            f"{existing.version_id!r} with manifest {existing.manifest_sha256}; refusing to "
            "redefine it with a different manifest (create a new version instead)"
        )


def _link_identity(record: LibraryEvaluationLinkRecord) -> tuple[object, ...]:
    """Every immutable field of a link, in the order a retry must reproduce."""
    return (
        record.version_id,
        record.manifest_sha256,
        record.campaign_id,
        record.design_id,
        record.candidate_id,
        record.symbol,
        record.timeframe,
        record.effective_inputs_sha256,
        record.native_result_reference,
    )


class StrategyLibraryRepository:
    """The sole SQL surface for the three `strategy_library_*` tables.

    Every write goes through `rtb.storage.db.transaction` (`BEGIN IMMEDIATE`),
    so concurrent identical registrations serialize on the write lock and
    converge on one row: the first commits, and the rest read it back as a
    replay.

    THE ARTIFACT STORE IS A CONSTRUCTION REQUIREMENT, and that is load-bearing
    rather than convenient. A version row is the authority every later
    evaluation resolves through, so `register_version()` proves the source blob
    exists and still hashes to the digest the row records BEFORE it commits -
    otherwise a caller that reached this repository directly could publish an
    authoritative-looking version that no recovery could ever return. Making it
    a constructor argument (never an optional collaborator) means there is no
    public construction of this repository that can commit a version without
    that proof; the one caller that has already published the bytes is
    `StrategyLibrary.publish_version()`.
    """

    def __init__(
        self, conn: sqlite3.Connection, *, artifacts: StrategyLibraryArtifactStore
    ) -> None:
        if not isinstance(artifacts, StrategyLibraryArtifactStore):
            raise StrategyLibraryContractError(
                "artifacts must be a StrategyLibraryArtifactStore built from an "
                "application-selected root; version registration cannot commit without "
                "a verified artifact boundary"
            )
        self._conn = conn
        self._artifacts = artifacts

    # -- strategies --------------------------------------------------------

    def register_strategy(
        self,
        *,
        library_strategy_id: str,
        name: str,
        description: str,
        created_at_utc: str,
    ) -> RegisteredStrategy:
        """Register the stable library identity, idempotently.

        `library_strategy_id` IS the request identity at this layer, so a
        replay with the same name/description returns the existing row and a
        replay with different descriptive content is refused rather than
        silently overwriting a human-authored name.
        """
        strategy_id = _require_identifier(library_strategy_id, field="library_strategy_id")
        identifier_name = _require_text(name, field="name")
        identifier_description = _require_text(description, field="description")
        timestamp = _require_timestamp_utc(created_at_utc, field="created_at_utc")
        with transaction(self._conn):
            existing = self._strategy(strategy_id)
            if existing is not None:
                same_content = (existing.name, existing.description) == (
                    identifier_name,
                    identifier_description,
                )
                if not same_content:
                    raise StrategyLibraryConflictError(
                        f"library strategy {strategy_id!r} already exists with a different "
                        "name or description"
                    )
                return RegisteredStrategy(strategy=existing, created=False)
            cursor = self._conn.execute(
                "INSERT INTO strategy_library_strategies "
                "(library_strategy_id, name, description, created_at_utc) VALUES (?, ?, ?, ?)",
                (strategy_id, identifier_name, identifier_description, timestamp),
            )
            row_id = cursor.lastrowid
        record = self._strategy_by_row_id(row_id)
        return RegisteredStrategy(strategy=record, created=True)

    def get_strategy(self, library_strategy_id: str) -> LibraryStrategyRecord | None:
        """Read one stable library identity. `None` on no row."""
        return self._strategy(library_strategy_id)

    def list_strategies(self) -> tuple[LibraryStrategyRecord, ...]:
        """Every library strategy in persisted creation order."""
        rows = self._conn.execute(
            f"SELECT {_STRATEGY_COLUMNS} FROM strategy_library_strategies ORDER BY id ASC"
        ).fetchall()
        return tuple(_strategy_record(row) for row in rows)

    # -- versions ----------------------------------------------------------

    def register_version(
        self,
        *,
        manifest: LibraryVersionManifest,
        registration_request_id: str,
        created_at_utc: str,
    ) -> RegisteredVersion:
        """Register one immutable version, idempotently.

        Identical request identity plus identical manifest returns the existing
        version (`created=False`); the same request with a DIFFERENT manifest
        raises `StrategyLibraryConflictError`. A `version_id` already bound to
        another request is refused for the same reason.

        BOTH success paths re-verify the artifact before returning or
        committing: a new version proves its blob exists and hashes to
        `manifest.source_sha256`, and a replay proves the blob its existing row
        names is still intact. `StrategyLibraryArtifactMissingError` /
        `StrategyLibraryArtifactIntegrityError` therefore leave NO row behind
        (and cannot be produced at all through `StrategyLibrary`, which
        publishes the bytes first). The refusal ORDER is deliberate: a conflict
        or an unknown library strategy is reported before the artifact is
        consulted, so the error names the real problem.
        """
        normalized = normalize_version_manifest(manifest)
        payload = version_manifest_payload(normalized)
        request_id = _require_identifier(registration_request_id, field="registration_request_id")
        timestamp = _require_timestamp_utc(created_at_utc, field="created_at_utc")
        with transaction(self._conn):
            replay = self.registration_for(request_id)
            if replay is not None:
                _require_matching_manifest(
                    replay,
                    manifest_sha256=payload.manifest_sha256,
                    registration_request_id=request_id,
                )
                self._artifacts.verify_source(replay.source_sha256)
                return RegisteredVersion(version=replay, created=False)
            bound = self._conn.execute(
                "SELECT registration_request_id FROM strategy_library_versions "
                "WHERE version_id = ?",
                (normalized.version_id,),
            ).fetchone()
            if bound is not None:
                raise StrategyLibraryConflictError(
                    f"library version {normalized.version_id!r} is already bound to registration "
                    f"request {bound[0]!r}"
                )
            if self._strategy(normalized.library_strategy_id) is None:
                raise StrategyLibraryContractError(
                    f"library strategy {normalized.library_strategy_id!r} is not registered; "
                    "register the stable library identity before its first version"
                )
            self._artifacts.verify_source(normalized.source_sha256)
            cursor = self._conn.execute(
                "INSERT INTO strategy_library_versions ("
                "version_id, library_strategy_id, registration_request_id, description, "
                "source_sha256, dependencies_json, dependencies_sha256, supported_inputs_json, "
                "supported_inputs_sha256, provenance_sha256, manifest_json, manifest_sha256, "
                "created_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    normalized.version_id,
                    normalized.library_strategy_id,
                    request_id,
                    normalized.description,
                    normalized.source_sha256,
                    payload.dependencies_json,
                    payload.dependencies_sha256,
                    payload.supported_inputs_json,
                    payload.supported_inputs_sha256,
                    normalized.provenance_sha256,
                    payload.manifest_json,
                    payload.manifest_sha256,
                    timestamp,
                ),
            )
            row_id = cursor.lastrowid
        record = self._version_by_row_id(row_id)
        return RegisteredVersion(version=record, created=True)

    def registration_for(self, registration_request_id: str) -> LibraryVersionRecord | None:
        """The version a registration request identity produced, if any.

        Read-only, and deliberately public: a caller retrying a registration
        needs to know whether its earlier attempt committed before it publishes
        any bytes again.
        """
        return self._version_where("registration_request_id", registration_request_id)

    def get_version(self, version_id: str) -> LibraryVersionRecord | None:
        """Read one immutable version, validating its canonical digests."""
        return self._version_where("version_id", version_id)

    def list_versions(self, library_strategy_id: str) -> tuple[LibraryVersionRecord, ...]:
        """Every version of one library strategy, oldest first."""
        rows = self._conn.execute(
            f"SELECT {_VERSION_COLUMNS} FROM strategy_library_versions "
            "WHERE library_strategy_id = ? ORDER BY id ASC",
            (library_strategy_id,),
        ).fetchall()
        return tuple(_version_record(row) for row in rows)

    def versions_for_provenance(self, provenance_sha256: str) -> tuple[LibraryVersionRecord, ...]:
        """Every version recovered from one exact native provenance chain.

        Read-only, and the lookup a later session uses to find the version a
        RE-DERIVED chain names instead of trusting a caller's spelling of a
        `version_id`. It is also how a pending registration's completion is
        observed: the pending row and the version row carry the same digest,
        so no mutable status column is needed anywhere.
        """
        digest = _require_sha256(provenance_sha256, field="provenance_sha256")
        rows = self._conn.execute(
            f"SELECT {_VERSION_COLUMNS} FROM strategy_library_versions "
            "WHERE provenance_sha256 = ? ORDER BY id ASC",
            (digest,),
        ).fetchall()
        return tuple(_version_record(row) for row in rows)

    # -- evaluation links --------------------------------------------------

    def register_evaluation_link(
        self,
        *,
        evaluation_link_id: str,
        version_id: str,
        effective_inputs: Mapping[str, Any],
        created_at_utc: str,
        campaign_id: int | None = None,
        design_id: str | None = None,
        candidate_id: int | None = None,
        symbol: str | None = None,
        timeframe: str | None = None,
        native_result_reference: str | None = None,
    ) -> RegisteredEvaluationLink:
        """Record one reuse of one version in one market evaluation.

        The row pins the version's MANIFEST digest, not merely its
        `version_id`, so an evaluation can never be read back as having used a
        version whose content later changed. Replaying the same
        `evaluation_link_id` with identical content is a no-op; replaying it
        with different content is refused.

        A native identity is all-or-nothing and must be internally consistent:
        naming a `design_id` or a `candidate_id` without the `campaign_id` they
        belong to is refused as partial identity, each named row must belong to
        the stated campaign, and a named candidate must be the exact candidate
        the named design minted. Migration 086's
        `strategy_library_evaluation_links_native_identity` trigger enforces the
        same rule structurally against raw SQL; this check exists so the
        refusal is a typed error naming the mismatch.
        """
        link_id = _require_identifier(evaluation_link_id, field="evaluation_link_id")
        resolved_version_id = _require_identifier(version_id, field="version_id")
        effective_json = canonical_object_json(effective_inputs, field="effective_inputs")
        effective_sha256 = sha256_hex(effective_json.encode())
        timestamp = _require_timestamp_utc(created_at_utc, field="created_at_utc")
        with transaction(self._conn):
            version = self._version_where("version_id", resolved_version_id)
            if version is None:
                raise StrategyLibraryNotFoundError(
                    f"library version {resolved_version_id!r} is not registered; an evaluation "
                    "link must resolve from a retained immutable version"
                )
            self._require_native_identity(
                campaign_id=campaign_id, design_id=design_id, candidate_id=candidate_id
            )
            identity = (
                resolved_version_id,
                version.manifest_sha256,
                campaign_id,
                design_id,
                candidate_id,
                symbol,
                timeframe,
                effective_sha256,
                native_result_reference,
            )
            existing = self._link(link_id)
            if existing is not None:
                if _link_identity(existing) != identity:
                    raise StrategyLibraryConflictError(
                        f"evaluation link {link_id!r} already exists with a different identity"
                    )
                return RegisteredEvaluationLink(link=existing, created=False)
            cursor = self._conn.execute(
                "INSERT INTO strategy_library_evaluation_links ("
                "evaluation_link_id, version_id, manifest_sha256, campaign_id, design_id, "
                "candidate_id, symbol, timeframe, effective_inputs_json, "
                "effective_inputs_sha256, native_result_reference, created_at_utc) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    link_id,
                    resolved_version_id,
                    version.manifest_sha256,
                    campaign_id,
                    design_id,
                    candidate_id,
                    symbol,
                    timeframe,
                    effective_json,
                    effective_sha256,
                    native_result_reference,
                    timestamp,
                ),
            )
            row_id = cursor.lastrowid
        record = self._link_by_row_id(row_id)
        return RegisteredEvaluationLink(link=record, created=True)

    def get_evaluation_link(self, evaluation_link_id: str) -> LibraryEvaluationLinkRecord | None:
        """Read one evaluation link. `None` on no row."""
        return self._link(evaluation_link_id)

    def register_pending_reuse_marker(
        self,
        *,
        design_id: str,
        version_id: str,
        manifest_sha256: str,
        source_sha256: str,
        created_at_utc: str,
    ) -> str:
        """Commit the immutable reuse write-ahead marker, idempotently.

        A target design can have only one marker. Exact retries converge, while
        any changed source/version identity is a conflict and leaves the first
        marker untouched. The migration trigger independently binds the marker
        to the DRAFTED design and exact version digests.
        """
        design_key = _require_identifier(design_id, field="design_id")
        version_key = _require_identifier(version_id, field="version_id")
        manifest_digest = _require_sha256(manifest_sha256, field="manifest_sha256")
        source_digest = _require_sha256(source_sha256, field="source_sha256")
        timestamp = _require_timestamp_utc(created_at_utc, field="created_at_utc")
        identity = {
            "design_id": design_key,
            "version_id": version_key,
            "manifest_sha256": manifest_digest,
            "source_sha256": source_digest,
        }
        marker_id = "reuse-pending-" + sha256_hex(
            canonical_object_json(identity, field="pending reuse identity").encode()
        )
        with transaction(self._conn):
            version = self._version_where("version_id", version_key)
            if (
                version is None
                or version.manifest_sha256 != manifest_digest
                or version.source_sha256 != source_digest
            ):
                raise StrategyLibraryConflictError(
                    "pending reuse marker does not match an immutable registered version"
                )
            existing = self._conn.execute(
                "SELECT marker_id, version_id, manifest_sha256, source_sha256 "
                "FROM strategy_library_pending_reuses WHERE design_id=?",
                (design_key,),
            ).fetchone()
            expected = (marker_id, version_key, manifest_digest, source_digest)
            if existing is not None:
                if tuple(existing) != expected:
                    raise StrategyLibraryConflictError(
                        f"target design {design_key!r} already has a pending reuse marker "
                        "for a different immutable source identity"
                    )
                return marker_id
            self._conn.execute(
                "INSERT INTO strategy_library_pending_reuses "
                "(marker_id,design_id,version_id,manifest_sha256,source_sha256,created_at_utc) "
                "VALUES (?,?,?,?,?,?)",
                (marker_id, design_key, version_key, manifest_digest, source_digest, timestamp),
            )
        return marker_id

    def require_reuse_marker_write_authority(
        self,
        *,
        design_id: str,
        version_id: str,
        manifest_sha256: str,
        source_sha256: str,
    ) -> None:
        """Allow only the exact library source writer under a durable marker."""
        row = self._conn.execute(
            "SELECT marker_id,version_id,manifest_sha256,source_sha256 "
            "FROM strategy_library_pending_reuses WHERE design_id=?",
            (design_id,),
        ).fetchone()
        expected = (
            "reuse-pending-" + sha256_hex(canonical_object_json({
                "design_id": design_id,
                "version_id": version_id,
                "manifest_sha256": manifest_sha256,
                "source_sha256": source_sha256,
            }, field="pending reuse identity").encode()),
            version_id,
            manifest_sha256,
            source_sha256,
        )
        if row is None or tuple(row) != expected:
            raise StrategyLibraryConflictError(
                f"target design {design_id!r} has no exact committed marker for this source"
            )
        self._validate_reuse_marker_link(design_id, row, allow_unresolved=True)

    def require_no_unresolved_reuse_marker(self, design_id: str) -> None:
        """Refuse an unresolved marker and fail closed on any link collision."""
        row = self._conn.execute(
            "SELECT marker_id,version_id,manifest_sha256,source_sha256 "
            "FROM strategy_library_pending_reuses WHERE design_id=?",
            (design_id,),
        ).fetchone()
        if row is not None:
            self._validate_reuse_marker_link(design_id, row)

    def require_no_reuse_source_write(self, design_id: str) -> None:
        """Ordinary authorship may not replace a source reserved for reuse."""
        row = self._conn.execute(
            "SELECT marker_id FROM strategy_library_pending_reuses WHERE design_id=?",
            (design_id,),
        ).fetchone()
        if row is not None:
            raise StrategyLibraryConflictError(
                f"design {design_id!r} has an immutable library-reuse marker; ordinary source "
                "writes are refused and only its exact materialization retry may write"
            )

    def _validate_reuse_marker_link(
        self, design_id: str, row: tuple[Any, ...], *, allow_unresolved: bool = False
    ) -> None:
        marker_id, version_id, manifest_sha256, source_sha256 = row
        expected_id = "reuse-pending-" + sha256_hex(canonical_object_json({
            "design_id": design_id,
            "version_id": version_id,
            "manifest_sha256": manifest_sha256,
            "source_sha256": source_sha256,
        }, field="pending reuse identity").encode())
        if marker_id != expected_id:
            raise StrategyLibraryIntegrityError(
                f"pending reuse marker for design {design_id!r} has a conflicting identity"
            )
        design = self._conn.execute(
            "SELECT campaign_id FROM strategy_designs WHERE design_id=?", (design_id,)
        ).fetchone()
        version = self._version_where("version_id", version_id)
        if (
            design is None or version is None
            or version.manifest_sha256 != manifest_sha256
            or version.source_sha256 != source_sha256
        ):
            raise StrategyLibraryIntegrityError(
                f"pending reuse marker for design {design_id!r} no longer matches its design "
                "and immutable version"
            )
        link = self._link("reuse-" + design_id)
        if link is None:
            if allow_unresolved:
                return
            raise StrategyLibraryConflictError(
                f"design {design_id!r} has an unresolved library-reuse marker; ordinary "
                "authoring, verification and dispatch are blocked until its exact link commits"
            )
        if (
            link.evaluation_link_id != "reuse-" + design_id
            or link.design_id != design_id
            or link.campaign_id != design[0]
            or link.candidate_id is not None
            or link.version_id != version_id
            or link.manifest_sha256 != manifest_sha256
        ):
            raise StrategyLibraryIntegrityError(
                f"the reuse link for design {design_id!r} conflicts with its durable pending "
                "marker; refusing to infer completion"
            )

    def _require_native_identity(
        self,
        *,
        campaign_id: int | None,
        design_id: str | None,
        candidate_id: int | None,
    ) -> None:
        """Fail closed on partial or mismatched native evaluation identities.

        The linkage authority is READ from the schema rather than assumed:
        `strategy_designs.candidate_id` is the design -> candidate binding
        migration 015 established (a nullable FK to `candidates(id)`, written
        once by the mint), and there is deliberately no reverse column on
        `candidates`. A design that never minted therefore cannot be linked to a
        candidate at all -- `strategy_designs.candidate_id` is NULL there, and
        NULL matches no candidate.
        """
        if (design_id is not None or candidate_id is not None) and campaign_id is None:
            raise StrategyLibraryContractError(
                "an evaluation link that names a design or a candidate must also name the "
                "campaign it belongs to; partial native identity is refused"
            )
        if design_id is not None:
            row = self._conn.execute(
                "SELECT campaign_id, candidate_id FROM strategy_designs WHERE design_id = ?",
                (design_id,),
            ).fetchone()
            if row is None:
                raise StrategyLibraryContractError(
                    f"native design {design_id!r} is not registered"
                )
            if campaign_id is not None and row[0] != campaign_id:
                raise StrategyLibraryContractError(
                    f"native design {design_id!r} belongs to campaign row {row[0]!r}, not to "
                    f"the stated campaign row {campaign_id!r}"
                )
            if candidate_id is not None and row[1] != candidate_id:
                raise StrategyLibraryContractError(
                    f"native candidate {candidate_id!r} is not the candidate minted from "
                    f"design {design_id!r}"
                )
        if candidate_id is not None:
            row = self._conn.execute(
                "SELECT campaign_id FROM candidates WHERE id = ?", (candidate_id,)
            ).fetchone()
            if row is None:
                raise StrategyLibraryContractError(
                    f"native candidate {candidate_id!r} is not registered"
                )
            if campaign_id is not None and row[0] != campaign_id:
                raise StrategyLibraryContractError(
                    f"native candidate {candidate_id!r} belongs to campaign row {row[0]!r}, "
                    f"not to the stated campaign row {campaign_id!r}"
                )

    def list_evaluation_links(self, version_id: str) -> tuple[LibraryEvaluationLinkRecord, ...]:
        """Every evaluation recorded against one version, oldest first."""
        rows = self._conn.execute(
            f"SELECT {_LINK_COLUMNS} FROM strategy_library_evaluation_links "
            "WHERE version_id = ? ORDER BY id ASC",
            (version_id,),
        ).fetchall()
        return tuple(_link_record(row) for row in rows)

    def evaluation_links_for_candidate(
        self, candidate_id: int
    ) -> tuple[LibraryEvaluationLinkRecord, ...]:
        """Every link recorded for one native candidate row id, oldest first.

        Read-only, and the native-identifier side of "links must be recoverable
        from native identifiers": the candidate is asked which library version
        its evaluation used, without this module ever writing to a native table.
        """
        rows = self._conn.execute(
            f"SELECT {_LINK_COLUMNS} FROM strategy_library_evaluation_links "
            "WHERE candidate_id = ? ORDER BY id ASC",
            (candidate_id,),
        ).fetchall()
        return tuple(_link_record(row) for row in rows)

    # -- private reads -----------------------------------------------------

    def _strategy(self, library_strategy_id: str) -> LibraryStrategyRecord | None:
        row = self._conn.execute(
            f"SELECT {_STRATEGY_COLUMNS} FROM strategy_library_strategies "
            "WHERE library_strategy_id = ?",
            (library_strategy_id,),
        ).fetchone()
        return _strategy_record(row) if row is not None else None

    def _strategy_by_row_id(self, row_id: int) -> LibraryStrategyRecord:
        row = self._conn.execute(
            f"SELECT {_STRATEGY_COLUMNS} FROM strategy_library_strategies WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise StrategyLibraryIntegrityError(
                f"library strategy row id {row_id} vanished during the post-commit reload"
            )
        return _strategy_record(row)

    def _version_where(self, column: str, value: object) -> LibraryVersionRecord | None:
        row = self._conn.execute(
            f"SELECT {_VERSION_COLUMNS} FROM strategy_library_versions WHERE {column} = ?",
            (value,),
        ).fetchone()
        return _version_record(row) if row is not None else None

    def _version_by_row_id(self, row_id: int) -> LibraryVersionRecord:
        row = self._conn.execute(
            f"SELECT {_VERSION_COLUMNS} FROM strategy_library_versions WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise StrategyLibraryIntegrityError(
                f"library version row id {row_id} vanished during the post-commit reload"
            )
        return _version_record(row)

    def _link(self, evaluation_link_id: str) -> LibraryEvaluationLinkRecord | None:
        row = self._conn.execute(
            f"SELECT {_LINK_COLUMNS} FROM strategy_library_evaluation_links "
            "WHERE evaluation_link_id = ?",
            (evaluation_link_id,),
        ).fetchone()
        return _link_record(row) if row is not None else None

    def _link_by_row_id(self, row_id: int) -> LibraryEvaluationLinkRecord:
        row = self._conn.execute(
            f"SELECT {_LINK_COLUMNS} FROM strategy_library_evaluation_links WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise StrategyLibraryIntegrityError(
                f"evaluation link row id {row_id} vanished during the post-commit reload"
            )
        return _link_record(row)


# --- Publication records (migration 087) ----------------------------------

_PENDING_COLUMNS = (
    "id, pending_id, library_strategy_id, design_id, campaign_id, candidate_id, "
    "provenance_sha256, authored_source_sha256, missing_metadata_json, "
    "missing_metadata_sha256, reason, created_at_utc"
)

_EVIDENCE_COLUMNS = (
    "id, evidence_id, version_id, provenance_sha256, check_kind, state, "
    "subject_source_sha256, subject_ex5_sha256, design_id, campaign_id, candidate_id, "
    "context_json, context_sha256, detail_json, detail_sha256, observed_at_utc, "
    "recorded_at_utc"
)

_ATTESTATION_COLUMNS = (
    "id, provenance_sha256, design_id, campaign_id, candidate_id, attestation_json, "
    "attestation_sha256, observed_at_utc, recorded_at_utc"
)

# --- Native smoke runs: claims and observations (migration 089) -----------

_SMOKE_RECEIPT_COLUMNS = (
    "id, smoke_receipt_id, run_identity, phase, design_id, campaign_row_id, campaign_id, "
    "strategy_id, generation_attempt_id, subject_source_sha256, subject_ex5_sha256, "
    "receipt_source_sha256, receipt_ex5_sha256, passed, trades, receipt_json, "
    "receipt_sha256, observed_at_utc, recorded_at_utc"
)


def _canonical_array_json(values: object, *, field: str) -> str:
    """The canonical document of a sorted, de-duplicated string array.

    Sorting is what makes a retry converge: two callers that listed the same
    missing fields in a different order must produce ONE digest, or the
    idempotent replay check would refuse a request that is genuinely the same.
    """
    if isinstance(values, (str, bytes)) or not isinstance(values, (list, tuple)):
        raise StrategyLibraryContractError(f"{field} must be a sequence of strings")
    items = []
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise StrategyLibraryContractError(f"{field} entries must be non-empty strings")
        items.append(value)
    return json.dumps(sorted(set(items)), sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class PreparedLibraryRow:
    """One validated row exactly as an ordinary writer inserts it (every column but `id`).

    `table` uses the durable authority's table names (`technical_evidence`,
    `native_smoke_receipts`) and `values` maps each column to its value, so the
    same object can name the row in a signed durable intent before the write.
    """

    table: str
    values: Mapping[str, Any]

    def intent_match(self) -> dict[str, Any]:
        """The row's identity for a durable intent: every column but `recorded_at_utc`."""
        return {key: value for key, value in self.values.items() if key != "recorded_at_utc"}


def prepare_technical_evidence_row(
    *,
    evidence_id: str,
    version_id: str,
    provenance_sha256: str,
    check_kind: str,
    state: str,
    subject_source_sha256: str | None,
    subject_ex5_sha256: str | None,
    design_id: str,
    campaign_id: str,
    candidate_id: str,
    context: Mapping[str, Any],
    detail: Mapping[str, Any],
    observed_at_utc: str,
    recorded_at_utc: str,
) -> PreparedLibraryRow:
    """Validate one technical evidence row and derive every column except `id`.

    Pure: no connection. `register_technical_evidence()` inserts exactly this
    row, so a durable intent can name the row before it is written (T4b1b).
    """
    evidence_key = _require_identifier(evidence_id, field="evidence_id")
    version_key = _require_identifier(version_id, field="version_id")
    provenance = _require_sha256(provenance_sha256, field="provenance_sha256")
    if check_kind not in LIBRARY_CHECK_KINDS:
        raise StrategyLibraryContractError(
            f"check_kind {check_kind!r} is not one of {', '.join(LIBRARY_CHECK_KINDS)}"
        )
    if state not in LIBRARY_CHECK_STATES:
        raise StrategyLibraryContractError(
            f"state {state!r} is not one of {', '.join(LIBRARY_CHECK_STATES)}"
        )
    subject_source = (
        None
        if subject_source_sha256 is None
        else _require_sha256(subject_source_sha256, field="subject_source_sha256")
    )
    subject_ex5 = (
        None
        if subject_ex5_sha256 is None
        else _require_sha256(subject_ex5_sha256, field="subject_ex5_sha256")
    )
    if state not in ("missing", "unavailable") and (
        subject_source is None or subject_ex5 is None
    ):
        raise StrategyLibraryContractError(
            f"a {state!r} {check_kind!r} observation must name the source and binary it "
            "was observed against; only 'missing'/'unavailable' may omit them"
        )
    design_key = _require_identifier(design_id, field="design_id")
    campaign_key = _require_identifier(campaign_id, field="campaign_id")
    candidate_key = _require_identifier(candidate_id, field="candidate_id")
    context_json = canonical_object_json(context, field="context")
    detail_json = canonical_object_json(detail, field="detail")
    observed = _require_timestamp_utc(observed_at_utc, field="observed_at_utc")
    recorded = _require_timestamp_utc(recorded_at_utc, field="recorded_at_utc")
    context_sha256 = sha256_hex(context_json.encode())
    detail_sha256 = sha256_hex(detail_json.encode())
    return PreparedLibraryRow(
        table="technical_evidence",
        values={
            "evidence_id": evidence_key, "version_id": version_key,
            "provenance_sha256": provenance, "check_kind": check_kind, "state": state,
            "subject_source_sha256": subject_source, "subject_ex5_sha256": subject_ex5,
            "design_id": design_key, "campaign_id": campaign_key,
            "candidate_id": candidate_key, "context_json": context_json,
            "context_sha256": context_sha256, "detail_json": detail_json,
            "detail_sha256": detail_sha256, "observed_at_utc": observed,
            "recorded_at_utc": recorded,
        },
    )


def _prepared_native_smoke_row(
    *,
    smoke_receipt_id: str,
    run_identity: str,
    phase: str,
    design_id: str,
    campaign_row_id: int,
    campaign_id: str,
    strategy_id: str,
    generation_attempt_id: str | None,
    subject_source_sha256: str,
    subject_ex5_sha256: str,
    receipt_source_sha256: str,
    receipt_ex5_sha256: str,
    passed: bool | None,
    trades: int | None,
    document_json: str,
    parsed_document: Mapping[str, Any],
    observed_at_utc: str,
    recorded_at_utc: str,
) -> PreparedLibraryRow:
    """Validate one smoke row of either phase and derive every column except `id`."""
    receipt_key = _require_identifier(smoke_receipt_id, field="smoke_receipt_id")
    run_key = _require_identifier(run_identity, field="run_identity")
    if phase not in ("claimed", "observed"):
        raise StrategyLibraryContractError(f"unknown smoke phase {phase!r}")
    design_key = _require_identifier(design_id, field="design_id")
    if type(campaign_row_id) is not int or campaign_row_id <= 0:
        raise StrategyLibraryContractError(
            "campaign_row_id must be a positive integer row id"
        )
    campaign_key = _require_identifier(campaign_id, field="campaign_id")
    strategy_key = _require_identifier(strategy_id, field="strategy_id")
    if generation_attempt_id is None:
        attempt_key: str | None = None
    else:
        attempt_key = _require_identifier(
            generation_attempt_id, field="generation_attempt_id"
        )
    subject_source = _require_sha256(
        subject_source_sha256, field="subject_source_sha256"
    )
    subject_ex5 = _require_sha256(subject_ex5_sha256, field="subject_ex5_sha256")
    receipt_source = _require_sha256(
        receipt_source_sha256, field="receipt_source_sha256"
    )
    receipt_ex5 = _require_sha256(receipt_ex5_sha256, field="receipt_ex5_sha256")
    observed = _require_timestamp_utc(observed_at_utc, field="observed_at_utc")
    recorded = _require_timestamp_utc(recorded_at_utc, field="recorded_at_utc")
    if parsed_document.get("observed_at_utc") != observed:
        raise StrategyLibraryContractError(
            "the smoke row document and its observed_at_utc argument must state the "
            "same timestamp; a row that contradicts itself could never be replayed "
            "faithfully"
        )
    if parsed_document.get("run_identity") != run_key:
        raise StrategyLibraryContractError(
            "the smoke row document and its run_identity argument must state the same "
            "run; a row whose identity disagreed with its own document could never be "
            "paired with the other phase of that run"
        )
    return PreparedLibraryRow(
        table="native_smoke_receipts",
        values={
            "smoke_receipt_id": receipt_key, "run_identity": run_key, "phase": phase,
            "design_id": design_key, "campaign_row_id": campaign_row_id,
            "campaign_id": campaign_key, "strategy_id": strategy_key,
            "generation_attempt_id": attempt_key, "subject_source_sha256": subject_source,
            "subject_ex5_sha256": subject_ex5, "receipt_source_sha256": receipt_source,
            "receipt_ex5_sha256": receipt_ex5, "passed": passed, "trades": trades,
            "receipt_json": document_json,
            "receipt_sha256": sha256_hex(document_json.encode()),
            "observed_at_utc": observed, "recorded_at_utc": recorded,
        },
    )


def prepare_native_smoke_claim_row(
    *,
    smoke_receipt_id: str,
    run_identity: str,
    design_id: str,
    campaign_row_id: int,
    campaign_id: str,
    strategy_id: str,
    generation_attempt_id: str | None,
    subject_source_sha256: str,
    subject_ex5_sha256: str,
    receipt_source_sha256: str,
    receipt_ex5_sha256: str,
    claim: Mapping[str, Any],
    observed_at_utc: str,
    recorded_at_utc: str,
) -> PreparedLibraryRow:
    """The exact pre-run CLAIM row `register_native_smoke_claim()` inserts (T4b1b)."""
    document_json, parsed = _smoke_document_json(claim, phase="claimed")
    return _prepared_native_smoke_row(
        smoke_receipt_id=smoke_receipt_id, run_identity=run_identity, phase="claimed",
        design_id=design_id, campaign_row_id=campaign_row_id, campaign_id=campaign_id,
        strategy_id=strategy_id, generation_attempt_id=generation_attempt_id,
        subject_source_sha256=subject_source_sha256, subject_ex5_sha256=subject_ex5_sha256,
        receipt_source_sha256=receipt_source_sha256, receipt_ex5_sha256=receipt_ex5_sha256,
        passed=None, trades=None, document_json=document_json, parsed_document=parsed,
        observed_at_utc=observed_at_utc, recorded_at_utc=recorded_at_utc,
    )


def prepared_row_from_values(
    table: str, values: Mapping[str, Any], *, recorded_at_utc: str
) -> PreparedLibraryRow:
    """Rebuild a prepared row from its recorded columns, refusing any disagreement.

    The recovery path (T4b1b) replays a row a signed durable intent named. The
    row is re-derived through the SAME preparation, so a recorded column that
    the preparation would not reproduce is refused rather than written.
    `recorded_at_utc` is when the replay records it (not part of row identity).
    """
    if not isinstance(values, Mapping):
        raise StrategyLibraryContractError("recorded row values must be a mapping")
    try:
        if table == "technical_evidence":
            prepared = prepare_technical_evidence_row(
                evidence_id=values["evidence_id"], version_id=values["version_id"],
                provenance_sha256=values["provenance_sha256"],
                check_kind=values["check_kind"], state=values["state"],
                subject_source_sha256=values["subject_source_sha256"],
                subject_ex5_sha256=values["subject_ex5_sha256"],
                design_id=values["design_id"], campaign_id=values["campaign_id"],
                candidate_id=values["candidate_id"],
                context=json.loads(values["context_json"]),
                detail=json.loads(values["detail_json"]),
                observed_at_utc=values["observed_at_utc"], recorded_at_utc=recorded_at_utc,
            )
        elif table == "native_smoke_receipts" and values.get("phase") == "claimed":
            prepared = prepare_native_smoke_claim_row(
                smoke_receipt_id=values["smoke_receipt_id"],
                run_identity=values["run_identity"], design_id=values["design_id"],
                campaign_row_id=values["campaign_row_id"], campaign_id=values["campaign_id"],
                strategy_id=values["strategy_id"],
                generation_attempt_id=values["generation_attempt_id"],
                subject_source_sha256=values["subject_source_sha256"],
                subject_ex5_sha256=values["subject_ex5_sha256"],
                receipt_source_sha256=values["receipt_source_sha256"],
                receipt_ex5_sha256=values["receipt_ex5_sha256"],
                claim=json.loads(values["receipt_json"]),
                observed_at_utc=values["observed_at_utc"], recorded_at_utc=recorded_at_utc,
            )
        else:
            raise StrategyLibraryContractError(
                f"recorded rows of {table!r} cannot be replayed by this codebase")
    except (KeyError, TypeError, ValueError) as exc:
        raise StrategyLibraryContractError(f"recorded {table} row is incomplete: {exc}") from exc
    recorded = {key: value for key, value in prepared.values.items() if key != "recorded_at_utc"}
    if recorded != {key: value for key, value in values.items() if key != "recorded_at_utc"}:
        raise StrategyLibraryContractError(
            f"recorded {table} row does not reproduce through its own preparation")
    return prepared


def _smoke_document_json(
    document: Mapping[str, Any], *, phase: str
) -> tuple[str, dict[str, Any]]:
    """Canonicalize one phase's document, refusing a phase it contradicts.

    The verdict is the whole difference between the two phases, so it is
    checked here as well as in the schema: an observation that states no
    result, or a claim that states one, is refused by name rather than by a
    raw CHECK violation.
    """
    if phase not in ("claimed", "observed"):
        raise StrategyLibraryContractError(f"unknown smoke phase {phase!r}")
    field = "claim" if phase == "claimed" else "receipt"
    document_json = canonical_object_json(document, field=field)
    parsed = json.loads(document_json)
    if phase == "claimed":
        if "passed" in parsed or "trades" in parsed:
            raise StrategyLibraryContractError(
                "a smoke claim must not state a verdict or a trade count; the run had "
                "not observed anything yet when the claim was written"
            )
    elif "passed" not in parsed or "trades" not in parsed:
        raise StrategyLibraryContractError(
            "a smoke observation must state its verdict and trade count"
        )
    return document_json, parsed


def newest_technical_evidence(
    records: Iterable[LibraryTechnicalEvidenceRecord],
) -> tuple[LibraryTechnicalEvidenceRecord | None, ...]:
    """The current row per `LIBRARY_CHECK_KINDS` member: the LAST one in `records`.

    `records` must arrive in the order they were inserted (row id ascending);
    `None` marks a kind with no row at all.
    """
    newest: dict[str, LibraryTechnicalEvidenceRecord] = {}
    for record in records:
        newest[record.check_kind] = record
    return tuple(newest.get(kind) for kind in LIBRARY_CHECK_KINDS)


def _pending_record(row: tuple[Any, ...]) -> LibraryRegistrationPendingRecord:
    record = LibraryRegistrationPendingRecord(*row)
    if sha256_hex(record.missing_metadata_json.encode()) != record.missing_metadata_sha256:
        raise StrategyLibraryIntegrityError(
            f"strategy library registration pending item {record.pending_id!r} disagrees "
            "with its own missing-metadata digest"
        )
    try:
        missing = json.loads(record.missing_metadata_json)
    except ValueError as exc:
        raise StrategyLibraryIntegrityError(
            f"strategy library registration pending item {record.pending_id!r} records "
            f"unusable missing-metadata JSON: {exc}"
        ) from exc
    if not isinstance(missing, list) or any(not isinstance(item, str) for item in missing):
        raise StrategyLibraryIntegrityError(
            f"strategy library registration pending item {record.pending_id!r} records a "
            "missing-metadata document that is not an array of strings"
        )
    return record


def _evidence_record(row: tuple[Any, ...]) -> LibraryTechnicalEvidenceRecord:
    record = LibraryTechnicalEvidenceRecord(*row)
    for document, digest, field in (
        (record.context_json, record.context_sha256, "context"),
        (record.detail_json, record.detail_sha256, "detail"),
    ):
        if sha256_hex(document.encode()) != digest:
            raise StrategyLibraryIntegrityError(
                f"strategy library technical evidence {record.evidence_id!r} disagrees with "
                f"its own {field} digest"
            )
        try:
            parsed = json.loads(document)
        except ValueError as exc:
            raise StrategyLibraryIntegrityError(
                f"strategy library technical evidence {record.evidence_id!r} records "
                f"unusable {field} JSON: {exc}"
            ) from exc
        if not isinstance(parsed, dict):
            raise StrategyLibraryIntegrityError(
                f"strategy library technical evidence {record.evidence_id!r} records a "
                f"{field} document that is not a JSON object"
            )
    if record.check_kind not in LIBRARY_CHECK_KINDS:
        raise StrategyLibraryIntegrityError(
            f"strategy library technical evidence {record.evidence_id!r} declares an "
            f"unknown check kind {record.check_kind!r}"
        )
    if record.state not in LIBRARY_CHECK_STATES:
        raise StrategyLibraryIntegrityError(
            f"strategy library technical evidence {record.evidence_id!r} declares an "
            f"unknown state {record.state!r}"
        )
    return record


def _attestation_record(row: tuple[Any, ...]) -> LibrarySemanticAttestationRecord:
    record = LibrarySemanticAttestationRecord(*row)
    if sha256_hex(record.attestation_json.encode()) != record.attestation_sha256:
        raise StrategyLibraryIntegrityError(
            f"strategy library native semantic attestation for provenance "
            f"{record.provenance_sha256!r} disagrees with its own digest"
        )
    try:
        parsed = json.loads(record.attestation_json)
    except ValueError as exc:
        raise StrategyLibraryIntegrityError(
            f"strategy library native semantic attestation for provenance "
            f"{record.provenance_sha256!r} records unusable JSON: {exc}"
        ) from exc
    if not isinstance(parsed, dict):
        raise StrategyLibraryIntegrityError(
            f"strategy library native semantic attestation for provenance "
            f"{record.provenance_sha256!r} is not a JSON object"
        )
    observed = parsed.get("observed_at_utc")
    if observed != record.observed_at_utc:
        raise StrategyLibraryIntegrityError(
            f"strategy library native semantic attestation for provenance "
            f"{record.provenance_sha256!r} records an observed-at timestamp that does not "
            "agree with its own document"
        )
    return record


def _smoke_receipt_record(row: tuple[Any, ...]) -> LibraryNativeSmokeReceiptRecord:
    raw = LibraryNativeSmokeReceiptRecord(*row)
    if raw.phase not in ("claimed", "observed"):
        raise StrategyLibraryIntegrityError(
            f"strategy library native smoke receipt {raw.smoke_receipt_id!r} records an "
            f"unknown phase {raw.phase!r}"
        )
    if not isinstance(raw.run_identity, str) or not raw.run_identity.strip():
        raise StrategyLibraryIntegrityError(
            f"strategy library native smoke receipt {raw.smoke_receipt_id!r} records no run "
            "identity"
        )
    passed = raw.passed
    if passed is not None and (type(passed) is not int or passed not in (0, 1)):
        raise StrategyLibraryIntegrityError(
            f"strategy library native smoke receipt {raw.smoke_receipt_id!r} records a "
            "passed flag that is not a stored boolean"
        )
    record = replace(raw, passed=None if passed is None else bool(passed))
    has_verdict = record.passed is not None and record.trades is not None
    if (record.phase == "observed") is not has_verdict:
        raise StrategyLibraryIntegrityError(
            f"strategy library native smoke receipt {record.smoke_receipt_id!r} records a "
            f"{record.phase!r} phase whose verdict and trade count disagree with it; an "
            "observation carries both and a claim carries neither"
        )
    if sha256_hex(record.receipt_json.encode()) != record.receipt_sha256:
        raise StrategyLibraryIntegrityError(
            f"strategy library native smoke receipt {record.smoke_receipt_id!r} disagrees "
            "with its own digest"
        )
    try:
        parsed = json.loads(record.receipt_json)
    except ValueError as exc:
        raise StrategyLibraryIntegrityError(
            f"strategy library native smoke receipt {record.smoke_receipt_id!r} records "
            f"unusable JSON: {exc}"
        ) from exc
    if not isinstance(parsed, dict):
        raise StrategyLibraryIntegrityError(
            f"strategy library native smoke receipt {record.smoke_receipt_id!r} is not a "
            "JSON object"
        )
    if (
        parsed.get("observed_at_utc") != record.observed_at_utc
        or parsed.get("run_identity") != record.run_identity
        or parsed.get("design_id") != record.design_id
        or parsed.get("campaign_id") != record.campaign_id
        or parsed.get("strategy_id") != record.strategy_id
        or parsed.get("subject_source_sha256") != record.subject_source_sha256
        or parsed.get("subject_ex5_sha256") != record.subject_ex5_sha256
        or parsed.get("passed") is not record.passed
        or parsed.get("trades") != record.trades
    ):
        raise StrategyLibraryIntegrityError(
            f"strategy library native smoke receipt {record.smoke_receipt_id!r} disagrees "
            "with its own document"
        )
    return record


class StrategyLibraryPendingReuseRepository:
    """Artifact-independent checks for the durable reuse write-ahead marker.

    This narrow reader is used by ordinary source writers and native dispatch
    guards, which must inspect pending reuse state without constructing an
    artifact store or gaining version-publication authority.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def require_no_unresolved_reuse_marker(self, design_id: str) -> None:
        row = self._conn.execute(
            "SELECT marker_id,version_id,manifest_sha256,source_sha256 "
            "FROM strategy_library_pending_reuses WHERE design_id=?",
            (design_id,),
        ).fetchone()
        if row is None:
            return
        marker_id, version_id, manifest_sha256, source_sha256 = row
        expected_id = "reuse-pending-" + sha256_hex(canonical_object_json({
            "design_id": design_id,
            "version_id": version_id,
            "manifest_sha256": manifest_sha256,
            "source_sha256": source_sha256,
        }, field="pending reuse identity").encode())
        if marker_id != expected_id:
            raise StrategyLibraryIntegrityError(
                f"pending reuse marker for design {design_id!r} has a conflicting identity"
            )
        version = self._conn.execute(
            "SELECT manifest_sha256,source_sha256 FROM strategy_library_versions "
            "WHERE version_id=?",
            (version_id,),
        ).fetchone()
        design = self._conn.execute(
            "SELECT campaign_id FROM strategy_designs WHERE design_id=?", (design_id,)
        ).fetchone()
        if version != (manifest_sha256, source_sha256) or design is None:
            raise StrategyLibraryIntegrityError(
                f"pending reuse marker for design {design_id!r} no longer matches its "
                "immutable version and target design"
            )
        link = self._conn.execute(
            "SELECT version_id,manifest_sha256,campaign_id,design_id,candidate_id "
            "FROM strategy_library_evaluation_links WHERE evaluation_link_id=?",
            ("reuse-" + design_id,),
        ).fetchone()
        if link is None:
            raise StrategyLibraryConflictError(
                f"design {design_id!r} has an unresolved immutable library-reuse marker"
            )
        if tuple(link) != (version_id, manifest_sha256, design[0], design_id, None):
            raise StrategyLibraryIntegrityError(
                f"the reuse link for design {design_id!r} conflicts with its durable marker"
            )

    def require_no_reuse_source_write(self, design_id: str) -> None:
        row = self._conn.execute(
            "SELECT marker_id FROM strategy_library_pending_reuses WHERE design_id=?",
            (design_id,),
        ).fetchone()
        if row is not None:
            raise StrategyLibraryConflictError(
                f"design {design_id!r} has an immutable library-reuse marker; ordinary source "
                "writes are refused and only its exact materialization retry may write"
            )

    def require_reuse_marker_write_authority(
        self,
        *,
        design_id: str,
        version_id: str,
        manifest_sha256: str,
        source_sha256: str,
    ) -> None:
        marker_id = "reuse-pending-" + sha256_hex(canonical_object_json({
            "design_id": design_id,
            "version_id": version_id,
            "manifest_sha256": manifest_sha256,
            "source_sha256": source_sha256,
        }, field="pending reuse identity").encode())
        row = self._conn.execute(
            "SELECT marker_id,version_id,manifest_sha256,source_sha256 "
            "FROM strategy_library_pending_reuses WHERE design_id=?",
            (design_id,),
        ).fetchone()
        if row is None or tuple(row) != (
            marker_id, version_id, manifest_sha256, source_sha256
        ):
            raise StrategyLibraryConflictError(
                f"target design {design_id!r} has no exact committed marker for this source"
            )
        version = self._conn.execute(
            "SELECT manifest_sha256,source_sha256 FROM strategy_library_versions "
            "WHERE version_id=?",
            (version_id,),
        ).fetchone()
        design = self._conn.execute(
            "SELECT campaign_id FROM strategy_designs WHERE design_id=?", (design_id,)
        ).fetchone()
        if version != (manifest_sha256, source_sha256) or design is None:
            raise StrategyLibraryIntegrityError(
                f"pending reuse marker for design {design_id!r} no longer matches its "
                "immutable version and target design"
            )
        link = self._conn.execute(
            "SELECT version_id,manifest_sha256,campaign_id,design_id,candidate_id "
            "FROM strategy_library_evaluation_links WHERE evaluation_link_id=?",
            ("reuse-" + design_id,),
        ).fetchone()
        if link is not None and tuple(link) != (
            version_id, manifest_sha256, design[0], design_id, None
        ):
            raise StrategyLibraryIntegrityError(
                f"the reuse link for design {design_id!r} conflicts with its durable marker"
            )


class StrategyLibraryPublicationRepository:
    """The sole SQL surface for migration 087's two append-only tables.

    Every write runs inside `rtb.storage.db.transaction` (`BEGIN IMMEDIATE`),
    so concurrent identical registrations serialize on the write lock and
    converge: the first commits, the rest read it back as a replay.

    Unlike `StrategyLibraryRepository`, this one takes NO artifact store. That
    is not an omission: these rows carry digests and observations, never bytes,
    so there is no blob whose presence a commit would have to prove. The bytes
    belong to the version row, which `StrategyLibraryRepository` still refuses
    to commit unverified.

    Migration 089's native smoke rows live here too, for the same reason: a row
    is a run's claim or its observation, made of digests and at most two
    scalars, and the one thing it must be able to prove -- that its subjects are
    the design and the campaign it names -- is enforced by the schema's own
    trigger.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get_version(self, version_id: str) -> LibraryVersionRecord | None:
        """Read immutable version metadata without requiring the artifact store.

        Dispatch provenance needs the write-once source digest and dependency
        manifest, not the retained blob. It must not guess or reopen the
        publication artifact root merely to authenticate a candidate build.
        """
        row = self._conn.execute(
            f"SELECT {_VERSION_COLUMNS} FROM strategy_library_versions WHERE version_id = ?",
            (version_id,),
        ).fetchone()
        return _version_record(row) if row is not None else None

    def get_evaluation_link(self, evaluation_link_id: str) -> LibraryEvaluationLinkRecord | None:
        """Read one validated evaluation link without constructing an artifact store."""
        return self._link(evaluation_link_id)

    def _link(self, evaluation_link_id: str) -> LibraryEvaluationLinkRecord | None:
        row = self._conn.execute(
            f"SELECT {_LINK_COLUMNS} FROM strategy_library_evaluation_links "
            "WHERE evaluation_link_id = ?",
            (evaluation_link_id,),
        ).fetchone()
        return _link_record(row) if row is not None else None

    # -- pending registrations --------------------------------------------

    def register_pending_registration(
        self,
        *,
        pending_id: str,
        library_strategy_id: str,
        design_id: str,
        campaign_id: str,
        candidate_id: str,
        provenance_sha256: str,
        authored_source_sha256: str,
        missing_metadata: object,
        reason: str,
        created_at_utc: str,
    ) -> RegisteredPendingRegistration:
        """Record one unresolved publication, idempotently.

        The same `pending_id` with the same content returns the existing row;
        the same `pending_id` with different content is refused rather than
        silently redefined -- exactly the rule `register_version()` applies to
        a registration request. Missing metadata is stored SORTED and
        de-duplicated, so a retry that listed the same gaps in another order
        converges instead of conflicting.
        """
        pending_key = _require_identifier(pending_id, field="pending_id")
        strategy_key = _require_identifier(library_strategy_id, field="library_strategy_id")
        design_key = _require_identifier(design_id, field="design_id")
        campaign_key = _require_identifier(campaign_id, field="campaign_id")
        candidate_key = _require_identifier(candidate_id, field="candidate_id")
        provenance = _require_sha256(provenance_sha256, field="provenance_sha256")
        authored = _require_sha256(authored_source_sha256, field="authored_source_sha256")
        missing_json = _canonical_array_json(missing_metadata, field="missing_metadata")
        missing_sha256 = sha256_hex(missing_json.encode())
        why = _require_text(reason, field="reason")
        timestamp = _require_timestamp_utc(created_at_utc, field="created_at_utc")
        identity = (
            strategy_key,
            design_key,
            campaign_key,
            candidate_key,
            provenance,
            authored,
            missing_json,
            missing_sha256,
            why,
        )
        with transaction(self._conn):
            existing = self._pending(pending_key)
            if existing is not None:
                if (
                    existing.library_strategy_id,
                    existing.design_id,
                    existing.campaign_id,
                    existing.candidate_id,
                    existing.provenance_sha256,
                    existing.authored_source_sha256,
                    existing.missing_metadata_json,
                    existing.missing_metadata_sha256,
                    existing.reason,
                ) != identity:
                    raise StrategyLibraryConflictError(
                        f"registration pending item {pending_key!r} already exists with "
                        "different provenance or different missing metadata"
                    )
                return RegisteredPendingRegistration(pending=existing, created=False)
            cursor = self._conn.execute(
                "INSERT INTO strategy_library_registration_pending ("
                "pending_id, library_strategy_id, design_id, campaign_id, candidate_id, "
                "provenance_sha256, authored_source_sha256, missing_metadata_json, "
                "missing_metadata_sha256, reason, created_at_utc) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    pending_key,
                    strategy_key,
                    design_key,
                    campaign_key,
                    candidate_key,
                    provenance,
                    authored,
                    missing_json,
                    missing_sha256,
                    why,
                    timestamp,
                ),
            )
            row_id = cursor.lastrowid
        return RegisteredPendingRegistration(pending=self._pending_by_row_id(row_id), created=True)

    def get_pending_registration(
        self, pending_id: str
    ) -> LibraryRegistrationPendingRecord | None:
        """Read one pending registration item. `None` on no row."""
        return self._pending(pending_id)

    def list_pending_registrations(self) -> tuple[LibraryRegistrationPendingRecord, ...]:
        """Every unresolved-at-write-time publication, oldest first.

        A row stays in this list forever: the table is append-only history, and
        whether the item is COMPLETE is answered by the version it points at
        (`StrategyLibraryRepository.versions_for_provenance()`), never by
        removing the item.
        """
        rows = self._conn.execute(
            f"SELECT {_PENDING_COLUMNS} FROM strategy_library_registration_pending "
            "ORDER BY id ASC"
        ).fetchall()
        return tuple(_pending_record(row) for row in rows)

    # -- technical evidence ------------------------------------------------

    def register_technical_evidence(
        self,
        *,
        evidence_id: str,
        version_id: str,
        provenance_sha256: str,
        check_kind: str,
        state: str,
        subject_source_sha256: str | None,
        subject_ex5_sha256: str | None,
        design_id: str,
        campaign_id: str,
        candidate_id: str,
        context: Mapping[str, Any],
        detail: Mapping[str, Any],
        observed_at_utc: str,
        recorded_at_utc: str,
    ) -> RegisteredTechnicalEvidence:
        """Append one observed check result, idempotently.

        The `version_id` must already exist and must record EXACTLY this
        `provenance_sha256`; migration 087's trigger enforces that
        structurally, and this method refuses before the insert so the failure
        is a typed error naming the mismatch. `missing`/`unavailable` are the
        only states permitted without a subject digest -- every other state
        describes a run that HAD one, and a run whose subject is unknown could
        not be matched against anything.
        """
        return self.register_prepared_technical_evidence(
            prepare_technical_evidence_row(
                evidence_id=evidence_id, version_id=version_id,
                provenance_sha256=provenance_sha256, check_kind=check_kind, state=state,
                subject_source_sha256=subject_source_sha256,
                subject_ex5_sha256=subject_ex5_sha256, design_id=design_id,
                campaign_id=campaign_id, candidate_id=candidate_id, context=context,
                detail=detail, observed_at_utc=observed_at_utc,
                recorded_at_utc=recorded_at_utc,
            )
        )

    def register_prepared_technical_evidence(
        self, row: PreparedLibraryRow
    ) -> RegisteredTechnicalEvidence:
        """`register_technical_evidence()` for a row `prepare_technical_evidence_row()` built.

        The SAME prepared row a caller may name in a durable intent is the row
        inserted here, so the hold and the write cannot describe two rows.
        """
        if not isinstance(row, PreparedLibraryRow) or row.table != "technical_evidence":
            raise StrategyLibraryContractError("a prepared technical evidence row is required")
        values = row.values
        evidence_key = values["evidence_id"]
        version_key = values["version_id"]
        provenance = values["provenance_sha256"]
        check_kind = values["check_kind"]
        state = values["state"]
        subject_source = values["subject_source_sha256"]
        subject_ex5 = values["subject_ex5_sha256"]
        design_key = values["design_id"]
        campaign_key = values["campaign_id"]
        candidate_key = values["candidate_id"]
        context_json = values["context_json"]
        context_sha256 = values["context_sha256"]
        detail_json = values["detail_json"]
        detail_sha256 = values["detail_sha256"]
        observed = values["observed_at_utc"]
        recorded = values["recorded_at_utc"]
        identity = (
            version_key,
            provenance,
            check_kind,
            state,
            subject_source,
            subject_ex5,
            design_key,
            campaign_key,
            candidate_key,
            context_json,
            context_sha256,
            detail_json,
            detail_sha256,
            observed,
        )
        with transaction(self._conn):
            existing = self._evidence(evidence_key)
            if existing is not None:
                if (
                    existing.version_id,
                    existing.provenance_sha256,
                    existing.check_kind,
                    existing.state,
                    existing.subject_source_sha256,
                    existing.subject_ex5_sha256,
                    existing.design_id,
                    existing.campaign_id,
                    existing.candidate_id,
                    existing.context_json,
                    existing.context_sha256,
                    existing.detail_json,
                    existing.detail_sha256,
                    existing.observed_at_utc,
                ) != identity:
                    raise StrategyLibraryConflictError(
                        f"technical evidence {evidence_key!r} already exists with different "
                        "content"
                    )
                return RegisteredTechnicalEvidence(evidence=existing, created=False)
            version = self._conn.execute(
                "SELECT provenance_sha256 FROM strategy_library_versions WHERE version_id = ?",
                (version_key,),
            ).fetchone()
            if version is None:
                raise StrategyLibraryNotFoundError(
                    f"library version {version_key!r} is not registered; technical evidence "
                    "cannot be appended to a version that does not exist"
                )
            if version[0] != provenance:
                raise StrategyLibraryConflictError(
                    f"library version {version_key!r} records provenance {version[0]!r}, so "
                    f"evidence for provenance {provenance!r} does not match it"
                )
            cursor = self._conn.execute(
                "INSERT INTO strategy_library_technical_evidence ("
                "evidence_id, version_id, provenance_sha256, check_kind, state, "
                "subject_source_sha256, subject_ex5_sha256, design_id, campaign_id, "
                "candidate_id, context_json, context_sha256, detail_json, detail_sha256, "
                "observed_at_utc, recorded_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                "?, ?, ?, ?)",
                (
                    evidence_key,
                    version_key,
                    provenance,
                    check_kind,
                    state,
                    subject_source,
                    subject_ex5,
                    design_key,
                    campaign_key,
                    candidate_key,
                    context_json,
                    context_sha256,
                    detail_json,
                    detail_sha256,
                    observed,
                    recorded,
                ),
            )
            row_id = cursor.lastrowid
        return RegisteredTechnicalEvidence(
            evidence=self._evidence_by_row_id(row_id), created=True
        )

    def get_technical_evidence(self, evidence_id: str) -> LibraryTechnicalEvidenceRecord | None:
        """Read one evidence row. `None` on no row."""
        return self._evidence(evidence_id)

    def list_technical_evidence(
        self, version_id: str
    ) -> tuple[LibraryTechnicalEvidenceRecord, ...]:
        """Every observation ever recorded for one version, oldest first."""
        version_key = _require_identifier(version_id, field="version_id")
        rows = self._conn.execute(
            f"SELECT {_EVIDENCE_COLUMNS} FROM strategy_library_technical_evidence "
            "WHERE version_id = ? ORDER BY id ASC",
            (version_key,),
        ).fetchall()
        return tuple(_evidence_record(row) for row in rows)

    def versions_bound_to_subject(self, *, design_id: str, campaign_id: str) -> tuple[str, ...]:
        """Every version whose technical evidence names this design and campaign.

        In native order: by each version's first evidence row id, never by name.
        """
        rows = self._conn.execute(
            "SELECT version_id, MIN(id) AS first_id FROM strategy_library_technical_evidence "
            "WHERE design_id = ? AND campaign_id = ? GROUP BY version_id ORDER BY first_id ASC",
            (design_id, campaign_id),
        ).fetchall()
        return tuple(row[0] for row in rows)

    def current_technical_evidence(
        self, version_id: str
    ) -> tuple[LibraryTechnicalEvidenceRecord | None, ...]:
        """The CURRENT evidence for each `LIBRARY_CHECK_KINDS` member, in that order.

        `None` in a slot means nothing has ever been recorded for that check on
        this version -- which is a DIFFERENT fact from a recorded `missing`, and
        the projection keeps them apart rather than collapsing both into a
        blank. "Current" is the highest-rowid row for the kind: evidence is a
        history, and the newest observation is the one that describes the
        version's present state.
        """
        version_key = _require_identifier(version_id, field="version_id")
        rows = self._conn.execute(
            f"SELECT {_EVIDENCE_COLUMNS} FROM strategy_library_technical_evidence "
            "WHERE version_id = ? ORDER BY id ASC",
            (version_key,),
        ).fetchall()
        return newest_technical_evidence(_evidence_record(row) for row in rows)

    # -- native semantic attestation ---------------------------------------

    def register_native_semantic_attestation(
        self,
        *,
        provenance_sha256: str,
        design_id: str,
        campaign_id: str,
        candidate_id: str,
        attestation: Mapping[str, Any],
        observed_at_utc: str,
        recorded_at_utc: str,
    ) -> RegisteredSemanticAttestation:
        """Record the semantic verdict the native mint observed, idempotently.

        ONE row per provenance chain. The same chain with the same document is
        a replay; the same chain with a DIFFERENT document is refused rather
        than overwritten, because a second verdict for one immutable chain
        could only mean the two authorities disagree -- and nothing here may
        choose between them. Nothing in this method writes a check state, a
        version or a pending item: it records what the mint observed and lets
        the service map it.
        """
        provenance = _require_sha256(provenance_sha256, field="provenance_sha256")
        design_key = _require_identifier(design_id, field="design_id")
        campaign_key = _require_identifier(campaign_id, field="campaign_id")
        candidate_key = _require_identifier(candidate_id, field="candidate_id")
        document_json = canonical_object_json(attestation, field="attestation")
        document_sha256 = sha256_hex(document_json.encode())
        observed = _require_timestamp_utc(observed_at_utc, field="observed_at_utc")
        recorded = _require_timestamp_utc(recorded_at_utc, field="recorded_at_utc")
        if json.loads(document_json).get("observed_at_utc") != observed:
            raise StrategyLibraryContractError(
                "the semantic attestation document and its observed_at_utc argument must "
                "state the same timestamp; a row that contradicts itself could never be "
                "replayed faithfully"
            )
        identity = (design_key, campaign_key, candidate_key, document_json, document_sha256)
        with transaction(self._conn):
            existing = self._attestation(provenance)
            if existing is not None:
                if (
                    existing.design_id,
                    existing.campaign_id,
                    existing.candidate_id,
                    existing.attestation_json,
                    existing.attestation_sha256,
                ) != identity:
                    raise StrategyLibraryConflictError(
                        f"provenance {provenance!r} already carries a different native "
                        "semantic attestation; a second verdict for one immutable chain is "
                        "refused rather than chosen between"
                    )
                return RegisteredSemanticAttestation(attestation=existing, created=False)
            cursor = self._conn.execute(
                "INSERT INTO strategy_library_native_semantic_attestations ("
                "provenance_sha256, design_id, campaign_id, candidate_id, attestation_json, "
                "attestation_sha256, observed_at_utc, recorded_at_utc) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    provenance,
                    design_key,
                    campaign_key,
                    candidate_key,
                    document_json,
                    document_sha256,
                    observed,
                    recorded,
                ),
            )
            row_id = cursor.lastrowid
        return RegisteredSemanticAttestation(
            attestation=self._attestation_by_row_id(row_id), created=True
        )

    def native_semantic_attestation(
        self, provenance_sha256: str
    ) -> LibrarySemanticAttestationRecord | None:
        """The native semantic verdict recorded for one chain, if any.

        Read-only, and the ONLY source a later publication may draw a semantic
        verdict from: a caller that names this chain can read the row, and no
        caller can write one.
        """
        provenance = _require_sha256(provenance_sha256, field="provenance_sha256")
        return self._attestation(provenance)

    # -- native smoke runs (migration 089) ---------------------------------

    def register_native_smoke_receipt(
        self,
        *,
        smoke_receipt_id: str,
        run_identity: str,
        design_id: str,
        campaign_row_id: int,
        campaign_id: str,
        strategy_id: str,
        generation_attempt_id: str | None,
        subject_source_sha256: str,
        subject_ex5_sha256: str,
        receipt_source_sha256: str,
        receipt_ex5_sha256: str,
        passed: bool,
        trades: int,
        receipt: Mapping[str, Any],
        observed_at_utc: str,
        recorded_at_utc: str,
    ) -> RegisteredNativeSmokeReceipt:
        """Append one native smoke OBSERVATION, idempotently.

        THE IDENTITY IS THE RUN AND ITS STORED DOCUMENT. `smoke_receipt_id` is
        derived by the sanctioned writer from the whole document it is about to
        store -- which carries the run's own identity, the subject digests and
        the observed moment -- so re-submitting the SAME observation of the
        SAME run converges on the existing row (`created is False`), while a
        genuinely different run, result, binary or source is a different
        identity and takes its own row. Deriving the identity from part of the
        document while comparing the whole of it on replay is the defect this
        row's own history must never repeat: the caller would be told "retry"
        and handed a conflict instead.

        The same run identity submitted with DIFFERENT content is refused
        rather than silently redefined: two disagreeing observations filed
        under one run could only mean one of the two writers is wrong, and
        nothing here may choose between them.

        AN OBSERVATION REQUIRES ITS RUN'S OWN CLAIM, ABOUT THE SAME SUBJECT, and
        that is checked here rather than assumed. `register_native_smoke_claim()`
        appended the run's identity and its exact artifacts before the run
        executed; an `observed` row with no claim, or with a claim taken against
        a DIFFERENT source/binary/receipt, would present a verdict whose
        predecessor nobody can verify -- which is the same unnameable state the
        claim exists to prevent. The read is inside the INSERT's own transaction,
        so no claim can appear or disappear between the check and the write, and
        migration 089's `..._observation_requires_claim` trigger enforces the
        identical rule for any writer that reaches the table directly.

        The design/campaign/strategy agreement this row claims is enforced
        structurally by migration 089's `..._subject` trigger, and checked here
        first so the failure is a typed error naming the mismatch rather than a
        raw SQLite abort.
        """
        if not isinstance(passed, bool):
            raise StrategyLibraryContractError("passed must be a boolean observation")
        if type(trades) is not int or trades < 0:
            raise StrategyLibraryContractError(
                "trades must be a non-negative integer trade count"
            )
        document_json, parsed = self._smoke_document(receipt, phase="observed")
        return self._register_native_smoke_row(
            smoke_receipt_id=smoke_receipt_id,
            run_identity=run_identity,
            phase="observed",
            design_id=design_id,
            campaign_row_id=campaign_row_id,
            campaign_id=campaign_id,
            strategy_id=strategy_id,
            generation_attempt_id=generation_attempt_id,
            subject_source_sha256=subject_source_sha256,
            subject_ex5_sha256=subject_ex5_sha256,
            receipt_source_sha256=receipt_source_sha256,
            receipt_ex5_sha256=receipt_ex5_sha256,
            passed=passed,
            trades=trades,
            document_json=document_json,
            parsed_document=parsed,
            observed_at_utc=observed_at_utc,
            recorded_at_utc=recorded_at_utc,
        )

    def register_native_smoke_claim(
        self,
        *,
        smoke_receipt_id: str,
        run_identity: str,
        design_id: str,
        campaign_row_id: int,
        campaign_id: str,
        strategy_id: str,
        generation_attempt_id: str | None,
        subject_source_sha256: str,
        subject_ex5_sha256: str,
        receipt_source_sha256: str,
        receipt_ex5_sha256: str,
        claim: Mapping[str, Any],
        observed_at_utc: str,
        recorded_at_utc: str,
    ) -> RegisteredNativeSmokeReceipt:
        """Append one native smoke run's CLAIM, idempotently.

        A claim is the run's durable statement that it was about to observe
        THESE artifacts. It states no verdict -- the schema refuses a claim
        document carrying `passed` or `trades` -- because a run that has not
        returned yet has not failed; recording it as a failure would make
        "smoke ran and failed" indistinguishable from "smoke ran and its result
        is not durable", which is exactly the distinction this table exists to
        preserve.

        It exists for a causality reason rather than for completeness. A run
        whose result never reaches the table used to leave no trace at all, so
        the PREVIOUS reading stayed at the head of the history and was read as
        the current one. With the claim written first, the newest row for an
        artifact pair is a claim with no observation, and the reader can report
        the check as unqualified instead of presenting a superseded verdict.

        IDEMPOTENT for the same reason an observation is: the identity comes
        from the whole stored document, so re-submitting one claim converges,
        while a different run identity takes its own row.
        """
        document_json, parsed = self._smoke_document(claim, phase="claimed")
        return self._register_native_smoke_row(
            smoke_receipt_id=smoke_receipt_id,
            run_identity=run_identity,
            phase="claimed",
            design_id=design_id,
            campaign_row_id=campaign_row_id,
            campaign_id=campaign_id,
            strategy_id=strategy_id,
            generation_attempt_id=generation_attempt_id,
            subject_source_sha256=subject_source_sha256,
            subject_ex5_sha256=subject_ex5_sha256,
            receipt_source_sha256=receipt_source_sha256,
            receipt_ex5_sha256=receipt_ex5_sha256,
            passed=None,
            trades=None,
            document_json=document_json,
            parsed_document=parsed,
            observed_at_utc=observed_at_utc,
            recorded_at_utc=recorded_at_utc,
        )

    def _smoke_document(
        self, document: Mapping[str, Any], *, phase: str
    ) -> tuple[str, dict[str, Any]]:
        """Canonicalize one phase's document (see `_smoke_document_json`)."""
        return _smoke_document_json(document, phase=phase)

    def _register_native_smoke_row(
        self,
        *,
        smoke_receipt_id: str,
        run_identity: str,
        phase: str,
        design_id: str,
        campaign_row_id: int,
        campaign_id: str,
        strategy_id: str,
        generation_attempt_id: str | None,
        subject_source_sha256: str,
        subject_ex5_sha256: str,
        receipt_source_sha256: str,
        receipt_ex5_sha256: str,
        passed: bool | None,
        trades: int | None,
        document_json: str,
        parsed_document: Mapping[str, Any],
        observed_at_utc: str,
        recorded_at_utc: str,
    ) -> RegisteredNativeSmokeReceipt:
        """The ONE writer of a native smoke row, for both phases.

        One writer rather than two, because the two phases share every column
        that makes the row honest -- its run identity, its subject binding and
        its replay comparison -- and a second implementation of that identity
        tuple is how one phase would drift from the other's rule.

        THE OBSERVED PHASE OWES ITS CLAIM, AND THE CHECK IS IN THIS
        TRANSACTION. The claim and the observation are two rows of one run, and
        the claim is what makes a lost result visible instead of letting an
        older verdict stand at the head of the history. So an `observed` INSERT
        first proves that this exact run already claimed THIS exact subject --
        nine columns, NULL-safe on the generation attempt -- and refuses by name
        otherwise. Reading inside `transaction(self._conn)` is what makes it a
        guarantee rather than a race: the claim cannot be inserted between the
        check and the write, and it cannot be rolled back out from under the
        observation either.
        """
        return self.register_prepared_native_smoke_row(
            _prepared_native_smoke_row(
                smoke_receipt_id=smoke_receipt_id, run_identity=run_identity, phase=phase,
                design_id=design_id, campaign_row_id=campaign_row_id,
                campaign_id=campaign_id, strategy_id=strategy_id,
                generation_attempt_id=generation_attempt_id,
                subject_source_sha256=subject_source_sha256,
                subject_ex5_sha256=subject_ex5_sha256,
                receipt_source_sha256=receipt_source_sha256,
                receipt_ex5_sha256=receipt_ex5_sha256, passed=passed, trades=trades,
                document_json=document_json, parsed_document=parsed_document,
                observed_at_utc=observed_at_utc, recorded_at_utc=recorded_at_utc,
            )
        )

    def register_prepared_native_smoke_row(
        self, row: PreparedLibraryRow
    ) -> RegisteredNativeSmokeReceipt:
        """Insert a smoke row `prepare_native_smoke_row()` built, under the usual rules.

        The SAME prepared row a caller may name in a durable intent is the row
        inserted here, so the hold and the write cannot describe two rows.
        """
        if not isinstance(row, PreparedLibraryRow) or row.table != "native_smoke_receipts":
            raise StrategyLibraryContractError("a prepared native smoke row is required")
        values = row.values
        receipt_key = values["smoke_receipt_id"]
        run_key = values["run_identity"]
        phase = values["phase"]
        design_key = values["design_id"]
        campaign_row_id = values["campaign_row_id"]
        campaign_key = values["campaign_id"]
        strategy_key = values["strategy_id"]
        attempt_key = values["generation_attempt_id"]
        subject_source = values["subject_source_sha256"]
        subject_ex5 = values["subject_ex5_sha256"]
        receipt_source = values["receipt_source_sha256"]
        receipt_ex5 = values["receipt_ex5_sha256"]
        passed = values["passed"]
        trades = values["trades"]
        document_json = values["receipt_json"]
        observed = values["observed_at_utc"]
        recorded = values["recorded_at_utc"]
        document_sha256 = sha256_hex(document_json.encode())
        identity = (
            run_key,
            phase,
            design_key,
            campaign_row_id,
            campaign_key,
            strategy_key,
            attempt_key,
            subject_source,
            subject_ex5,
            receipt_source,
            receipt_ex5,
            passed,
            trades,
            document_json,
            document_sha256,
            observed,
        )
        with transaction(self._conn):
            existing = self._smoke_receipt(receipt_key)
            if existing is None:
                existing = self._smoke_row_for_run(run_key, phase)
            if existing is not None:
                if (
                    existing.run_identity,
                    existing.phase,
                    existing.design_id,
                    existing.campaign_row_id,
                    existing.campaign_id,
                    existing.strategy_id,
                    existing.generation_attempt_id,
                    existing.subject_source_sha256,
                    existing.subject_ex5_sha256,
                    existing.receipt_source_sha256,
                    existing.receipt_ex5_sha256,
                    existing.passed,
                    existing.trades,
                    existing.receipt_json,
                    existing.receipt_sha256,
                    existing.observed_at_utc,
                ) != identity:
                    raise StrategyLibraryConflictError(
                        f"native smoke run {run_key!r} ({phase}) already exists with "
                        "different content; two disagreeing records for one run phase are "
                        "refused rather than chosen between"
                    )
                return RegisteredNativeSmokeReceipt(receipt=existing, created=False)
            subject = self._conn.execute(
                "SELECT d.campaign_id, c.campaign_id, "
                "json_extract(d.design_json,'$.strategy_id') "
                "FROM strategy_designs d JOIN campaigns c ON c.id=d.campaign_id "
                "WHERE d.design_id=?",
                (design_key,),
            ).fetchone()
            if subject is None:
                raise StrategyLibraryNotFoundError(
                    f"native design {design_key!r} is not registered; a smoke observation "
                    "cannot be filed against an authorship that does not exist"
                )
            if subject[0] != campaign_row_id or subject[1] != campaign_key:
                raise StrategyLibraryConflictError(
                    f"native design {design_key!r} belongs to campaign row {subject[0]!r} "
                    f"({subject[1]!r}), not to the named campaign {campaign_key!r}; refusing "
                    "to file a smoke observation against another campaign's design"
                )
            if subject[2] != strategy_key:
                raise StrategyLibraryConflictError(
                    f"native design {design_key!r} records strategy {subject[2]!r}, not "
                    f"{strategy_key!r}"
                )
            if phase == "observed":
                self._require_matching_smoke_claim(
                    run_key=run_key,
                    design_key=design_key,
                    campaign_row_id=campaign_row_id,
                    campaign_key=campaign_key,
                    strategy_key=strategy_key,
                    attempt_key=attempt_key,
                    subject_source=subject_source,
                    subject_ex5=subject_ex5,
                    receipt_source=receipt_source,
                    receipt_ex5=receipt_ex5,
                )
            cursor = self._conn.execute(
                "INSERT INTO strategy_library_native_smoke_receipts ("
                "smoke_receipt_id, run_identity, phase, design_id, campaign_row_id, "
                "campaign_id, strategy_id, generation_attempt_id, subject_source_sha256, "
                "subject_ex5_sha256, receipt_source_sha256, receipt_ex5_sha256, passed, "
                "trades, receipt_json, receipt_sha256, observed_at_utc, recorded_at_utc) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    receipt_key,
                    run_key,
                    phase,
                    design_key,
                    campaign_row_id,
                    campaign_key,
                    strategy_key,
                    attempt_key,
                    subject_source,
                    subject_ex5,
                    receipt_source,
                    receipt_ex5,
                    None if passed is None else int(passed),
                    trades,
                    document_json,
                    document_sha256,
                    observed,
                    recorded,
                ),
            )
            row_id = cursor.lastrowid
        return RegisteredNativeSmokeReceipt(
            receipt=self._smoke_receipt_by_row_id(row_id), created=True
        )

    def _require_matching_smoke_claim(
        self,
        *,
        run_key: str,
        design_key: str,
        campaign_row_id: int,
        campaign_key: str,
        strategy_key: str,
        attempt_key: str | None,
        subject_source: str,
        subject_ex5: str,
        receipt_source: str,
        receipt_ex5: str,
    ) -> None:
        """Refuse an observation whose run has no claim, or a different one.

        MUST BE CALLED INSIDE THE INSERT'S TRANSACTION. Reading the claim
        outside it would admit the race this exists to close: a claim written
        between the read and the INSERT (or removed between them) would leave an
        observation whose predecessor does not exist, which is precisely the
        state migration 089's `..._observation_requires_claim` trigger also
        refuses -- this check exists so the caller gets a typed, named conflict
        instead of a raw SQLite abort.

        BOTH FAILURES ARE REFUSALS, never a repair. Nothing here writes, edits
        or "completes" a claim on the caller's behalf: a claim is the run's own
        statement about what it was about to observe, and manufacturing one
        afterwards would make the write-ahead ordering unverifiable while
        appearing to satisfy it.
        """
        claimed = self._smoke_row_for_run(run_key, "claimed")
        if claimed is None:
            raise StrategyLibraryConflictError(
                f"native smoke run {run_key!r} has no durable claim, so its observed "
                "result cannot be filed: an observation is the second half of a run whose "
                "subject was declared BEFORE it executed, and a verdict whose predecessor "
                "does not exist could never be told apart from one taken against other "
                "artifacts"
            )
        claimed_subject = (
            claimed.design_id,
            claimed.campaign_row_id,
            claimed.campaign_id,
            claimed.strategy_id,
            claimed.generation_attempt_id,
            claimed.subject_source_sha256,
            claimed.subject_ex5_sha256,
            claimed.receipt_source_sha256,
            claimed.receipt_ex5_sha256,
        )
        observed_subject = (
            design_key,
            campaign_row_id,
            campaign_key,
            strategy_key,
            attempt_key,
            subject_source,
            subject_ex5,
            receipt_source,
            receipt_ex5,
        )
        if claimed_subject != observed_subject:
            raise StrategyLibraryConflictError(
                f"native smoke run {run_key!r} claimed different artifacts than this "
                "observation reports, so the result cannot be filed against that claim: "
                "the claim names what the run was about to observe and the observation "
                "must be the result of exactly that, never of another build"
            )

    def get_native_smoke_receipt(
        self, smoke_receipt_id: str
    ) -> LibraryNativeSmokeReceiptRecord | None:
        """Read one native smoke receipt by its identity. `None` on no row."""
        return self._smoke_receipt(
            _require_identifier(smoke_receipt_id, field="smoke_receipt_id")
        )

    def list_native_smoke_receipts(
        self, *, design_id: str, campaign_id: str
    ) -> tuple[LibraryNativeSmokeReceiptRecord, ...]:
        """Every smoke OBSERVATION for one design within one campaign, oldest first.

        SCOPED BY BOTH IDENTITIES, never by the design alone. A smoke run
        belongs to the authorship that produced the artifacts, and a design
        cannot move between campaigns -- but a query that named only the design
        would be answering a narrower question than the caller asked, so the
        campaign is part of the WHERE clause rather than of the caller's care.

        A HISTORY, not a single row: the qualifying run may have happened
        before or after an earlier failed one, so the READER -- not this method
        -- decides which observation describes the current artifacts.

        CLAIMS ARE EXCLUDED, deliberately. A `claimed` row states that a run
        was about to happen; it carries no verdict, so returning it from a read
        named for receipts would hand a caller a row whose `passed` is `None`
        under a contract that promises a result. The reader that must see both
        phases uses `list_native_smoke_rows()`.
        """
        design_key = _require_identifier(design_id, field="design_id")
        campaign_key = _require_identifier(campaign_id, field="campaign_id")
        rows = self._conn.execute(
            f"SELECT {_SMOKE_RECEIPT_COLUMNS} FROM strategy_library_native_smoke_receipts "
            "WHERE design_id = ? AND campaign_id = ? AND phase = 'observed' ORDER BY id ASC",
            (design_key, campaign_key),
        ).fetchall()
        return tuple(_smoke_receipt_record(row) for row in rows)

    def list_native_smoke_rows(
        self, *, design_id: str, campaign_id: str
    ) -> tuple[LibraryNativeSmokeReceiptRecord, ...]:
        """Both phases of every smoke run for one authorship, oldest first.

        ONE ORDERED HISTORY is the whole point: the rows are appended as the
        runs happen (a claim before its run, an observation after it), so the
        NEWEST row for an artifact pair is the run's claim while its result is
        still outstanding and its observation once that result is persisted.
        Splitting the two phases into two reads would force the reader to
        compare moments across two sequences, which is exactly the comparison
        that cannot be made safely when two runs share a timestamp.
        """
        design_key = _require_identifier(design_id, field="design_id")
        campaign_key = _require_identifier(campaign_id, field="campaign_id")
        rows = self._conn.execute(
            f"SELECT {_SMOKE_RECEIPT_COLUMNS} FROM strategy_library_native_smoke_receipts "
            "WHERE design_id = ? AND campaign_id = ? ORDER BY id ASC",
            (design_key, campaign_key),
        ).fetchall()
        return tuple(_smoke_receipt_record(row) for row in rows)

    # -- private reads -----------------------------------------------------

    def _smoke_receipt(
        self, smoke_receipt_id: str
    ) -> LibraryNativeSmokeReceiptRecord | None:
        row = self._conn.execute(
            f"SELECT {_SMOKE_RECEIPT_COLUMNS} FROM strategy_library_native_smoke_receipts "
            "WHERE smoke_receipt_id = ?",
            (smoke_receipt_id,),
        ).fetchone()
        return _smoke_receipt_record(row) if row is not None else None

    def _smoke_row_for_run(
        self, run_identity: str, phase: str
    ) -> LibraryNativeSmokeReceiptRecord | None:
        """The row one run already has for one phase, if any.

        The row identity and the run identity are two uniqueness axes, so a
        re-submission under either one has to converge or refuse by NAME. This
        read is what makes the second axis a typed conflict instead of a raw
        SQLite abort from the reinsert guard.
        """
        row = self._conn.execute(
            f"SELECT {_SMOKE_RECEIPT_COLUMNS} FROM strategy_library_native_smoke_receipts "
            "WHERE run_identity = ? AND phase = ?",
            (run_identity, phase),
        ).fetchone()
        return _smoke_receipt_record(row) if row is not None else None

    def _smoke_receipt_by_row_id(self, row_id: int) -> LibraryNativeSmokeReceiptRecord:
        row = self._conn.execute(
            f"SELECT {_SMOKE_RECEIPT_COLUMNS} FROM strategy_library_native_smoke_receipts "
            "WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise StrategyLibraryIntegrityError(
                f"native smoke receipt row id {row_id} vanished during the post-commit "
                "reload"
            )
        return _smoke_receipt_record(row)

    def _attestation(
        self, provenance_sha256: str
    ) -> LibrarySemanticAttestationRecord | None:
        row = self._conn.execute(
            f"SELECT {_ATTESTATION_COLUMNS} FROM strategy_library_native_semantic_attestations "
            "WHERE provenance_sha256 = ?",
            (provenance_sha256,),
        ).fetchone()
        return None if row is None else _attestation_record(row)

    def _attestation_by_row_id(self, row_id: int) -> LibrarySemanticAttestationRecord:
        row = self._conn.execute(
            f"SELECT {_ATTESTATION_COLUMNS} FROM strategy_library_native_semantic_attestations "
            "WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return _attestation_record(row)

    def _pending(self, pending_id: str) -> LibraryRegistrationPendingRecord | None:
        row = self._conn.execute(
            f"SELECT {_PENDING_COLUMNS} FROM strategy_library_registration_pending "
            "WHERE pending_id = ?",
            (pending_id,),
        ).fetchone()
        return _pending_record(row) if row is not None else None

    def _pending_by_row_id(self, row_id: int) -> LibraryRegistrationPendingRecord:
        row = self._conn.execute(
            f"SELECT {_PENDING_COLUMNS} FROM strategy_library_registration_pending "
            "WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise StrategyLibraryIntegrityError(
                f"registration pending row id {row_id} vanished during the post-commit reload"
            )
        return _pending_record(row)

    def _evidence(self, evidence_id: str) -> LibraryTechnicalEvidenceRecord | None:
        row = self._conn.execute(
            f"SELECT {_EVIDENCE_COLUMNS} FROM strategy_library_technical_evidence "
            "WHERE evidence_id = ?",
            (evidence_id,),
        ).fetchone()
        return _evidence_record(row) if row is not None else None

    def _evidence_by_row_id(self, row_id: int) -> LibraryTechnicalEvidenceRecord:
        row = self._conn.execute(
            f"SELECT {_EVIDENCE_COLUMNS} FROM strategy_library_technical_evidence "
            "WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise StrategyLibraryIntegrityError(
                f"technical evidence row id {row_id} vanished during the post-commit reload"
            )
        return _evidence_record(row)


# --- Publication facade ---------------------------------------------------


class StrategyLibrary:
    """The sanctioned writer: publish the bytes, then commit the version row.

    The two halves are composed here, in this order, and nowhere else. A caller
    that reaches the repository directly can still register a version, but only
    this path guarantees the blob existed before the row did -- which is what
    makes "a visible row always points at bytes that were written" true rather
    than merely intended.
    """

    def __init__(
        self, conn: sqlite3.Connection, *, artifacts: StrategyLibraryArtifactStore
    ) -> None:
        if not isinstance(artifacts, StrategyLibraryArtifactStore):
            raise StrategyLibraryContractError(
                "artifacts must be a StrategyLibraryArtifactStore built from an "
                "application-selected root"
            )
        self._repository = StrategyLibraryRepository(conn, artifacts=artifacts)
        self._artifacts = artifacts

    @property
    def repository(self) -> StrategyLibraryRepository:
        """The SQL repository this facade writes through."""
        return self._repository

    @property
    def artifacts(self) -> StrategyLibraryArtifactStore:
        """The managed artifact root this facade publishes into."""
        return self._artifacts

    def publish_version(
        self,
        *,
        manifest: LibraryVersionManifest,
        source_bytes: bytes,
        registration_request_id: str,
        created_at_utc: str,
    ) -> PublishedVersion:
        """Publish `source_bytes` and register the version that names them.

        Refuses a manifest whose `source_sha256` does not describe the bytes
        supplied, BEFORE anything is written: a version row that names different
        bytes than it stores is the one corruption this design cannot detect
        afterwards.
        """
        normalized = normalize_version_manifest(manifest)
        if not isinstance(source_bytes, bytes):
            raise StrategyLibraryContractError("source bytes must be bytes")
        digest = sha256_hex(source_bytes)
        if digest != normalized.source_sha256:
            raise StrategyLibraryArtifactIntegrityError(
                f"the supplied source bytes hash to {digest}, not to the manifest's "
                f"{normalized.source_sha256}; refusing to publish a version that does not "
                "describe its own bytes"
            )
        payload = version_manifest_payload(normalized)
        request_id = _require_identifier(registration_request_id, field="registration_request_id")
        replay = self._repository.registration_for(request_id)
        if replay is not None:
            _require_matching_manifest(
                replay,
                manifest_sha256=payload.manifest_sha256,
                registration_request_id=request_id,
            )
        self._artifacts.publish_source(source_bytes)
        registered = self._repository.register_version(
            manifest=normalized,
            registration_request_id=request_id,
            created_at_utc=created_at_utc,
        )
        return PublishedVersion(
            version=registered.version,
            created=registered.created,
            source_sha256=digest,
        )

    def recover_version_source(self, version_id: str) -> bytes:
        """Return the exact source bytes one version records.

        Refuses a missing blob, and refuses a blob whose bytes no longer hash
        to the digest the row records. A refusal here is a real integrity
        finding, never a retry signal: nothing in this module repairs or
        re-publishes history.
        """
        record = self._repository.get_version(version_id)
        if record is None:
            raise StrategyLibraryNotFoundError(
                f"library version {version_id!r} is not registered"
            )
        return self._artifacts.load_source(record.source_sha256)
