"""The approved-package manifest builder and checksum primitives (Phase
6, change `phase-6-approved-package-freezing`, PR1) -- PURE functions
only: no DB access, no clock/random reads, no mutation of any kind.
`rtb.campaign.approval_gate.freeze_approved_package()` (PR4) is the
only caller in normal operation.

`build_manifest()` produces a plain, JSON-serializable `dict` snapshot
of everything the frozen package identifies and stands behind (spec
`approved-package-freezing`, requirement "Deterministic, Canonical
Manifest and Checksum"):

  - `manifest_version`: `MANIFEST_VERSION` (`1`) -- bumped only if this
    schema itself ever changes shape.
  - `identity`: the strategy's own registered identity fields
    (`strategy_id`, `version`, `magic_number`, `symbol`, `timeframe`) --
    NOT the candidate's; the candidate is one attempt at realizing this
    identity, the strategy row is the durable, registered lineage.
  - `candidate`: the candidate's own stable text `candidate_id`, the
    owning campaign's own stable text `campaign_id` (never either row's
    INTEGER database primary key -- a manifest must stay meaningful
    across a restore into a DIFFERENT database, where those integers
    are not portable), `params_json` embedded VERBATIM (the exact bytes
    `rtb.storage.campaigns.CandidateRepository` persisted, never
    re-parsed/re-serialized -- re-serializing a caller-supplied JSON
    string can silently reorder keys or reformat floats, which would
    make the checksum a checksum of THIS function's own re-encoding
    choices instead of the actual persisted candidate), `generation`,
    `optimization_passes`, `parameter_count` (kept as their native
    JSON-number type), `complexity_score` via `repr()` (a `float`
    stored as its own `repr()` string, never re-encoded by `json.dumps`'s
    own float formatting -- see `canonical_manifest_json()`'s docstring
    for why), and `created_at_utc`.
  - `code_sha256`: the caller-precomputed, format-validated checksum of
    the `.mq5`/`.ex5` EA source this package identifies (see
    `hash_ea_source()` below) -- the source bytes themselves are NOT
    archived (spec requirement "Code Identity via Read-Only Checksum,
    Not Archival", a documented limitation).
  - `evidence`: one sub-dict per upstream robustness gate --
    `oos`/`walk_forward`/`sensitivity`/`monte_carlo` -- each a snapshot
    of that gate's OWN persisted evidence-row columns, with every
    `*_json` column embedded VERBATIM (same reasoning as
    `candidate.params_json` above) and every `float` column via
    `repr()`. Every DB row id -- each row's own primary key, and every
    foreign key back to `candidates`/`campaigns`/`backtests` -- is
    EXCLUDED: those are database-instance artifacts, not portable
    package identity, and are already redundant with the stable text
    identifiers captured in `candidate`/`identity` above.

`canonical_manifest_json()` and `package_sha256()` together implement
the "canonical serialization, byte-identical checksum" half of the spec
requirement: `json.dumps(manifest, sort_keys=True, separators=(",",
":"))`, UTF-8 encoded, is the SAME canonical recipe `rtb.storage.ingest`
already uses for `run_hash()` (design decision "canonical serialization
= the run_hash() recipe, reused verbatim") -- `sort_keys=True` makes key
ORDER irrelevant (a dict built with keys in any insertion order
produces byte-identical output), and the tight `separators` strip all
insignificant whitespace. The stored `manifest_json` column IS exactly
this canonical string -- re-hashing it forever reproduces
`package_sha256` with nothing but `hashlib.sha256(manifest_json.encode())`.

Every `float`-typed manifest field goes through `repr()` BEFORE ever
reaching `json.dumps()` -- becoming a JSON STRING, not a JSON number --
so `canonical_manifest_json()` never depends on `json.dumps()`'s own
float-to-text formatting (which is not guaranteed byte-stable the way
Python's own `repr(float)` round-trip guarantee is, CPython >= 3.1) and
never risks a `-0.0`/`0.0` or trailing-zero ambiguity silently changing
the checksum across a future Python/json version. `int`-typed fields
(`generation`, `optimization_passes`, `parameter_count`, and the
identity's `version`/`magic_number`) are NOT re-encoded this way -- JSON
integer formatting has no such ambiguity.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from pathlib import Path

from rtb.storage.campaigns import (
    Campaign,
    Candidate,
    MonteCarloResultRecord,
    OOSResult,
    SensitivityResultRecord,
    WalkForwardResultRecord,
)
from rtb.storage.repositories import Strategy

__all__ = [
    "MANIFEST_VERSION",
    "build_manifest",
    "build_professional_lineage",
    "canonical_manifest_json",
    "hash_ea_source",
    "package_sha256",
    "validate_code_sha256",
]

MANIFEST_VERSION = 1
"""The manifest schema's own version -- bumped only if this dict's
shape itself ever changes, independent of `rtb.storage.schema`'s
`PRAGMA user_version` (which tracks the DATABASE schema, not this
in-memory/JSON document shape)."""

_MAX_EA_SOURCE_SIZE_BYTES = 10 * 1024 * 1024
"""10 MiB -- mirrors `rtb.tester.report._MAX_REPORT_SIZE_BYTES`'s own
stat-before-read size-bound pattern (phase-4c review backlog fix),
sized for a genuine EA source file rather than a tester report."""

_HASH_CHUNK_SIZE_BYTES = 64 * 1024
"""64 KiB streamed read chunks -- `hash_ea_source()` never loads the
whole file into memory at once, unlike `report.py`'s single
`read_bytes()` (a report is parsed as text afterward; a source file is
only ever hashed, so streaming is strictly better here)."""

_CODE_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def build_professional_lineage(
    *,
    instruction: str,
    instruction_sha256: str,
    request_json: str,
    design_json: str,
    contract_version: str,
    template_version: str,
    provider_metadata: Mapping[str, str] | None,
    source_sha256: str,
    binary_sha256: str,
    stage_parameters: Mapping[str, object],
    tester_profile_json: str,
    tester_receipts_json: tuple[str, ...],
    dataset_identities: tuple[str, ...],
    trials_json: tuple[str, ...],
    total_search_cost: int,
    robustness_config: Mapping[str, object],
    runtime_versions: Mapping[str, str],
    policy_json: str,
) -> str:
    """Return canonical complete decision lineage for a professional freeze.

    JSON evidence is embedded verbatim where byte identity matters.  The
    helper is independent of mutable defaults and performs no I/O.
    """
    for name, digest in (
        ("instruction_sha256", instruction_sha256),
        ("source_sha256", source_sha256),
        ("binary_sha256", binary_sha256),
    ):
        if _CODE_SHA256_PATTERN.fullmatch(digest) is None:
            raise ValueError(f"{name} must be a lowercase sha256 digest")
    if total_search_cost <= 0 or total_search_cost != len(trials_json):
        raise ValueError("total_search_cost must equal the number of persisted trials")
    payload: dict[str, object] = {
        "lineage_version": 1,
        "instruction": {"text": instruction, "sha256": instruction_sha256},
        "request_json": request_json,
        "design_json": design_json,
        "generation": {
            "contract_version": contract_version,
            "template_version": template_version,
            "provider_metadata": dict(provider_metadata or {}),
            "source_sha256": source_sha256,
            "binary_sha256": binary_sha256,
        },
        "stage_parameters": dict(stage_parameters),
        "tester": {
            "profile_json": tester_profile_json,
            "receipts_json": list(tester_receipts_json),
            "dataset_identities": list(dataset_identities),
        },
        "trials": {"rows_json": list(trials_json), "total_search_cost": total_search_cost},
        "robustness_config": dict(robustness_config),
        "runtime_versions": dict(runtime_versions),
        "policy_json": policy_json,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


def validate_code_sha256(code_sha256: str) -> None:
    """Raise `ValueError` unless `code_sha256` is exactly 64 lowercase
    hex characters -- a caller/config programming error (an
    already-wrong or malformed digest supplied to the freeze gate), not
    an evidence-completeness failure, so this is a plain `ValueError`,
    never `IncompleteApprovalEvidenceError` (mirrors
    `sensitivity_gate._validate_sensitivity_aggregates()`'s own
    plain-`ValueError` treatment of an out-of-range TRUSTED
    threshold)."""
    if not isinstance(code_sha256, str) or _CODE_SHA256_PATTERN.fullmatch(code_sha256) is None:
        raise ValueError(
            "code_sha256 must be a 64-character lowercase hex sha256 digest, got "
            f"{code_sha256!r}"
        )


def hash_ea_source(path: str | Path) -> str:
    """Read-only sha256 of the EA source file at `path` -- `stat()`
    BEFORE ever opening the file (mirrors
    `rtb.tester.report._read_report_text()`'s own stat-before-read
    pattern), fail-closed with `ValueError` on an empty file or a file
    exceeding `_MAX_EA_SOURCE_SIZE_BYTES` (10 MiB), streamed in 64 KiB
    chunks so the whole file is never held in memory at once. Never
    writes to `path`, never touches its mtime -- purely a read.

    Judgment Day Fix 4 (resilience): the `stat()`-based size bound above
    only checks the file's size BEFORE `open()` -- it is a TOCTOU
    (`stat()`-then-`open()`) window, not a hard guarantee: the file
    could grow after `stat()` but before/during the streamed read (e.g.
    a concurrent writer, or a symlink retargeted mid-read). A running
    cumulative-byte counter in the read loop below closes that window:
    if the TOTAL bytes actually read ever exceeds
    `_MAX_EA_SOURCE_SIZE_BYTES`, this function fails closed with
    `ValueError` regardless of what `stat()` reported, so the size bound
    holds even against a file that grows after the initial check."""
    path = Path(path)
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise ValueError(f"EA source at {path!r} could not be stat()'d: {exc}") from exc

    if size == 0:
        raise ValueError(f"EA source at {path!r} is empty; refusing to hash an empty file")
    if size > _MAX_EA_SOURCE_SIZE_BYTES:
        raise ValueError(
            f"EA source at {path!r} is {size} bytes, exceeding the "
            f"{_MAX_EA_SOURCE_SIZE_BYTES}-byte size bound for a genuine EA source "
            "file; refusing to read the whole file into memory"
        )

    digest = hashlib.sha256()
    total_read = 0
    try:
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(_HASH_CHUNK_SIZE_BYTES)
                if not chunk:
                    break
                total_read += len(chunk)
                if total_read > _MAX_EA_SOURCE_SIZE_BYTES:
                    raise ValueError(
                        f"EA source at {path!r} grew past the "
                        f"{_MAX_EA_SOURCE_SIZE_BYTES}-byte size bound while being read "
                        "(exceeded after stat()'s own pre-read check); refusing to "
                        "hash it"
                    )
                digest.update(chunk)
    except OSError as exc:
        raise ValueError(f"EA source at {path!r} could not be read: {exc}") from exc

    return digest.hexdigest()


def build_manifest(
    *,
    strategy: Strategy,
    campaign: Campaign,
    candidate: Candidate,
    code_sha256: str,
    oos: OOSResult,
    walk_forward: WalkForwardResultRecord,
    sensitivity: SensitivityResultRecord,
    monte_carlo: MonteCarloResultRecord,
    professional_lineage_json: str | None = None,
    professional_policy_json: str | None = None,
) -> dict[str, object]:
    """Build the plain, JSON-serializable manifest `dict` for one
    approved package -- PURE, no DB access, no mutation. Raises
    `ValueError` (via `validate_code_sha256()`) if `code_sha256` is not
    a 64-character lowercase hex digest. See the module docstring for
    the exact field layout and the "why" behind every VERBATIM/`repr()`/
    excluded-id choice."""
    validate_code_sha256(code_sha256)

    manifest: dict[str, object] = {
        "manifest_version": MANIFEST_VERSION,
        "identity": {
            "strategy_id": strategy.strategy_id,
            "version": strategy.version,
            "magic_number": strategy.magic_number,
            "symbol": strategy.symbol,
            "timeframe": strategy.timeframe,
        },
        "candidate": {
            "candidate_id": candidate.candidate_id,
            "campaign_id": campaign.campaign_id,
            "params_json": candidate.params_json,
            "generation": candidate.generation,
            "optimization_passes": candidate.optimization_passes,
            "parameter_count": candidate.parameter_count,
            "complexity_score": repr(candidate.complexity_score),
            "created_at_utc": candidate.created_at_utc,
        },
        "code_sha256": code_sha256,
        "evidence": {
            "oos": {
                "metrics_json": oos.metrics_json,
                "passed": int(oos.passed),
                "recorded_at_utc": oos.recorded_at_utc,
            },
            "walk_forward": {
                "fold_windows_json": walk_forward.fold_windows_json,
                "fold_metrics_json": walk_forward.fold_metrics_json,
                "profitable_fold_fraction": repr(walk_forward.profitable_fold_fraction),
                "max_fold_profit_share": repr(walk_forward.max_fold_profit_share),
                "passed": int(walk_forward.passed),
                "recorded_at_utc": walk_forward.recorded_at_utc,
            },
            "sensitivity": {
                "base_params_json": sensitivity.base_params_json,
                "grid_points_json": sensitivity.grid_points_json,
                "grid_metrics_json": sensitivity.grid_metrics_json,
                "robust_point_fraction": repr(sensitivity.robust_point_fraction),
                "baseline_net_profit": repr(sensitivity.baseline_net_profit),
                "evaluation_from_utc": sensitivity.evaluation_from_utc,
                "evaluation_to_utc": sensitivity.evaluation_to_utc,
                "passed": int(sensitivity.passed),
                "recorded_at_utc": sensitivity.recorded_at_utc,
            },
            "monte_carlo": {
                "passed": int(monte_carlo.passed),
                "real_max_drawdown": repr(monte_carlo.real_max_drawdown),
                "result_json": monte_carlo.result_json,
                "recorded_at_utc": monte_carlo.recorded_at_utc,
            },
        },
    }
    if professional_lineage_json is not None or professional_policy_json is not None:
        if professional_lineage_json is None or professional_policy_json is None:
            raise ValueError("professional manifest requires both lineage and pinned policy")
        json.loads(professional_lineage_json)
        json.loads(professional_policy_json)
        manifest["professional_evidence"] = {
            "lineage_json": professional_lineage_json,
            "policy_json": professional_policy_json,
        }
    return manifest


def canonical_manifest_json(manifest: Mapping[str, object]) -> str:
    """The canonical, byte-stable JSON serialization of `manifest` --
    `json.dumps(manifest, sort_keys=True, separators=(",", ":"))`, the
    SAME recipe `rtb.storage.ingest.run_hash()` already uses. Two calls
    with the SAME logical manifest content ALWAYS produce byte-identical
    output, regardless of the dict's own key insertion order (spec
    `approved-package-freezing`, requirement "Deterministic, Canonical
    Manifest and Checksum")."""
    return json.dumps(manifest, sort_keys=True, separators=(",", ":"))


def package_sha256(canonical_bytes: bytes) -> str:
    """sha256 hex digest of `canonical_bytes` -- the UTF-8-encoded
    output of `canonical_manifest_json()`. The stored `manifest_json`
    column is exactly that canonical string, so re-encoding it and
    calling this function again always reproduces the SAME
    `package_sha256` forever."""
    return hashlib.sha256(canonical_bytes).hexdigest()
