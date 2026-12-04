"""Pure workspace-authoring domain for `rtb.flow` (change
`rtb-flow-generation-front`, Slice 4b-i-a, design-slice4b-i.md §§ "The
four authoring tools" / "The context-injection seam").

`AuthoringWorkspace` bundles the three things register/list/read/write
need -- a `sqlite3.Connection`, a `workspace_root`, and a `kernel_root`
-- with NO `mcp` import, NO wall clock, and NO randomness: every
function below takes `created_at_utc`/other timestamps as an explicit
caller-supplied argument (the wall clock is introduced only at the
`rtb.mcp.authoring` composition root, design-slice4b-i.md § "The
context-injection seam").

`register_strategy_design()` composes THREE already-hardened building
blocks in a strict, atomicity-preserving order -- validate (pure) ->
`scaffold_project()` (idempotent filesystem write) ->
`StrategyDesignRepository.draft()` (the write-once DB commit point) --
see this module's own function docstring for why that order is the one
that can never leave an orphaned authoritative row.

`list_project_files()`/`read_project_file()`/`read_project_file_bytes()`/
`write_project_file()` all
resolve a design's own workspace directory
(`workspace_root/<design_id>/`) via the SAME two-layer discipline
`rtb.flow.generation.scaffold_project()` and `rtb.flow.adapters.
_safe_rmtree()` already established: a cheap shape check first (a safe-
slug `design_id`, and for `write` a shape-rejected `relpath`), then a
`os.path.realpath()` + `Path.is_relative_to()` containment check that
also defeats a symlink component resolving outside the trusted root.
The two bases are NOT the same, and that asymmetry is deliberate:
`list_project_files()`/`read_project_file()` speak paths relative to
`design_root` (whole-workspace forensic reads), while
`write_project_file()` speaks paths relative to `design_root/Experts`
(its write base). A path returned by `list_project_files()` therefore
cannot be fed back into `write_project_file()` -- which is why the
latter refuses any `relpath` carrying a directory component at all (see
its own step 4b).

`write_project_file()` additionally confines every write to the
design's own `Experts/` subtree and asserts (belt-and-braces) that no
write can ever land under `Include/` -- the audited, sha256-pinned
kernel copy `scaffold_project()` wrote is structurally unreachable by a
`write_project_file()` call (design-slice4b-i.md § "Threat Matrix").

`write_project_file_exclusive()` (feature `reusable-strategy-library`,
work unit T4b) is the SIBLING that cannot replace an existing
destination, added next to `write_project_file()` rather than by
changing it, because the ordinary LLM-authoring semantics -- "write my
content at this name" -- are exactly what confined library
materialization must not have. It reuses this module's whole write
sandbox (safe `design_id` slug, realpath containment under the design's
own `Experts/`, no symlink/junction component, no `Include/`, `.mq5`
only, DRAFTED-only, inside the shared write lock) and differs in
exactly two respects, both deliberate:

- the destination is DERIVED from the design's own persisted row
  (`<StrategyDesign.strategy_id>.mq5`) and is therefore not a parameter:
  no caller can name a location, so the base asymmetry documented above
  cannot be got wrong by one;
- the file is created with the OS's EXCLUSIVE create (`O_CREAT|O_EXCL`),
  so a destination that appears between any read this codebase performs
  and the create itself is a REFUSAL, never a silent replacement. An
existing destination is read back through the confined reader and
compared BYTE for byte: identical bytes are a verified no-op (that is
what makes a retry idempotent), and anything else -- different bytes, an
unreadable destination, or a destination that vanished between the
failed exclusive create and the read -- raises
`ProjectSourceConflictError` and writes nothing.

`write_project_file()` is deliberately NOT rebuilt on top of that
sibling: its overwrite semantics are the ones its own MCP callers and
its pinned RED matrix already describe, and silently narrowing them
would be a behaviour change to every authored byte in this codebase.

`content` passed to `write_project_file()` is a caller-supplied runtime
argument -- entry/exit logic text a human/LLM authoring session drafts
for the candidate's own `Experts/*.mq5`. Nothing in this module ever
issues an MT5 trade-mutation call itself; the whole-tree structural
source scan (`backend/tests/test_permissions.py::TestNoTradeCapabilityExists`)
covers this file like every other file under `backend/src/rtb`."""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from rtb.campaign.limits import CampaignLimits
from rtb.campaign.usage import strategy_complexity
from rtb.flow.errors import (
    DesignRegistrationError,
    FlowError,
    ProjectFileNotFoundError,
    WorkspacePathError,
)
from rtb.flow.fingerprint import strategy_fingerprint
from rtb.flow.generation import scaffold_project
from rtb.flow.models import StrategyDesign
from rtb.flow.validator import validate_strategy_design_for_registration
from rtb.flow.workspace_paths import (
    _check_no_symlink_ancestor,
    _is_symlink_or_junction,
    reject_reserved_windows_device_name,
    reject_symlinked_design_root,
)
from rtb.storage.attempt_memory import AttemptMemoryRepository, FamilyMemory, PriorAttempt
from rtb.storage.authored_revisions import AuthoredRevisionBinding, AuthoredRevisionRepository
from rtb.storage.campaigns import Campaign
from rtb.storage.db import transaction
from rtb.storage.strategy_designs import (
    PriorAttemptRecord,
    StrategyDesignRecord,
    StrategyDesignRepository,
)
from rtb.storage.strategy_library import (
    StrategyLibraryConflictError,
    StrategyLibraryPendingReuseRepository,
)

__all__ = [
    "AuthoringWorkspace",
    "check_prior_attempts",
    "pre_mint_structural_complexity_preview",
    "list_project_files",
    "ProjectSourceConflictError",
    "ProjectSourceWrite",
    "read_project_file",
    "read_project_file_bytes",
    "register_strategy_design",
    "write_project_file",
    "write_project_file_exclusive",
]

# A safe path segment -- IDENTICAL shape to `rtb.flow.generation.
# _CANDIDATE_ID_PATTERN` / `StrategyDesign.strategy_id`'s own slug
# discipline (lowercase alnum/`_`/`-`, 3-64 chars, starting with an
# alnum). Duplicated here rather than imported, mirroring `generation.
# py`'s own established convention of a small, stable, per-module local
# pattern rather than a shared constant module.
_DESIGN_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{2,63}$")


@dataclass(frozen=True, slots=True)
class AuthoringWorkspace:
    """The pure-layer authoring context: a DB connection + the two
    filesystem roots every authoring function needs. No `mcp` import, no
    clock, no randomness (design-slice4b-i.md § "The context-injection
    seam")."""

    conn: sqlite3.Connection
    workspace_root: Path
    kernel_root: Path


# The ONLY file extension `write_project_file()` may author -- see its
# own step 8b for why a generated project is exactly one file.
_WRITABLE_SUFFIX = ".mq5"


def _validate_relpath_shape(relpath: str) -> None:
    """Cheap shape layer (design-slice4b-i.md § write-sandbox step 4):
    reject an absolute POSIX path, a drive-qualified or absolute Windows
    path, any `relpath` whose path segments contain a literal `..`, or
    any `relpath` containing a `:` character -- BEFORE any path is
    resolved or touches the filesystem. The `:` rejection closes an
    NTFS Alternate-Data-Stream vector (e.g. `file.mq5:hidden:$DATA`): on
    Windows, such a `relpath` would otherwise shape-pass and write a
    hidden ADS that `list_project_files`/`read_project_file` cannot
    enumerate."""
    if ":" in relpath:
        raise WorkspacePathError(
            f"relpath {relpath!r} must not contain ':' (NTFS alternate-data-stream risk)"
        )
    posix_path = PurePosixPath(relpath)
    windows_path = PureWindowsPath(relpath)
    if posix_path.is_absolute() or windows_path.is_absolute() or windows_path.drive:
        raise WorkspacePathError(f"relpath {relpath!r} must not be absolute or drive-qualified")
    if ".." in posix_path.parts or ".." in windows_path.parts:
        raise WorkspacePathError(f"relpath {relpath!r} must not contain '..' path segments")


def _check_design_id_slug_and_containment(
    workspace: AuthoringWorkspace, design_id: str
) -> tuple[Path, Path]:
    """Shared slug + realpath-containment check for `design_root` under
    `workspace_root` -- used by every one of the four authoring
    functions. Returns `(design_root, resolved_design_root)`; raises
    `WorkspacePathError` on an unsafe `design_id` or a `design_root` that
    would resolve outside `workspace_root`. Does NOT check whether
    `design_root` exists -- callers decide the missing-workspace error
    type (`ProjectFileNotFoundError` for read/list,
    `WorkspacePathError` for write; design-slice4b-i.md §§ "list/read" /
    "write")."""
    if not _DESIGN_ID_PATTERN.fullmatch(design_id):
        raise WorkspacePathError(
            f"design_id {design_id!r} is not a safe path segment -- must match "
            f"{_DESIGN_ID_PATTERN.pattern!r}"
        )
    # D6 (design.md § "the reserved-name guard lives with the other path
    # guards"): `_DESIGN_ID_PATTERN` is the IDENTICAL regex to `rtb.flow.
    # generation._CANDIDATE_ID_PATTERN`, so a reserved Windows device
    # name (e.g. `con`, `nul`) shape-passes here exactly like it does
    # there, and would otherwise crash `mkdir()` untyped instead of
    # raising this module's own documented `WorkspacePathError`.
    reject_reserved_windows_device_name(design_id, error_type=WorkspacePathError)
    workspace_root = Path(workspace.workspace_root)
    design_root = reject_symlinked_design_root(
        workspace_root, design_id, error_type=WorkspacePathError
    )
    resolved_workspace_root = Path(os.path.realpath(str(workspace_root)))
    resolved_design_root = Path(os.path.realpath(str(design_root)))
    if not resolved_design_root.is_relative_to(resolved_workspace_root):
        raise WorkspacePathError(
            f"design workspace {resolved_design_root} would resolve outside workspace_root "
            f"{resolved_workspace_root}; refusing"
        )
    return design_root, resolved_design_root


def _resolve_design_root_for_read(
    workspace: AuthoringWorkspace, design_id: str
) -> tuple[Path, Path]:
    design_root, resolved_design_root = _check_design_id_slug_and_containment(workspace, design_id)
    if not resolved_design_root.is_dir():
        raise ProjectFileNotFoundError(
            f"no scaffolded workspace directory found for design_id {design_id!r} under "
            f"{resolved_design_root} -- register_strategy_design must run first"
        )
    return design_root, resolved_design_root


def _resolve_design_root_for_write(
    workspace: AuthoringWorkspace, design_id: str
) -> tuple[Path, Path]:
    design_root, resolved_design_root = _check_design_id_slug_and_containment(workspace, design_id)
    if not resolved_design_root.is_dir():
        raise WorkspacePathError(
            f"no scaffolded workspace directory found for design_id {design_id!r} under "
            f"{resolved_design_root} -- register_strategy_design must run first"
        )
    return design_root, resolved_design_root


def _prior_attempt_payload(record: PriorAttemptRecord) -> dict[str, object]:
    """Shared pure formatter for one `PriorAttemptRecord` -> the JSON-
    shaped advisory dict `register_strategy_design()`/
    `check_prior_attempts()` both return (design-slice5.md § 6.1)."""
    return {
        "design_id": record.design_id,
        "generation_outcome": record.generation_outcome,
        "failure_stage": record.failure_stage,
        "candidate_id": record.candidate_id,
        "candidate_state": record.candidate_state,
        "recorded_at": record.recorded_at,
    }


def _declared_axis_payload(attempt: PriorAttempt) -> list[dict[str, object]]:
    """The DECLARED search shape of one prior attempt's campaign.

    Relative only -- axis name, step size, step count. NO absolute
    coordinate of any kind, and the declared min/max were removed for
    that reason after a reviewer showed they were one: a grid that RAN
    proves the generator's pre-flight bound check passed, which pins the
    base into `[min + n*step, max - n*step]` -- an interval tight bounds
    collapse to a single value. On a second optimization pass that base
    IS the previous winner, so the bounds reopened the very leak
    `rtb.storage.attempt_memory`'s docstring records.

    DECLARED, not necessarily executed: the campaign pins its axes
    before any candidate drives, so read this together with the
    attempt's own `reached_optimization`."""
    return [
        {
            "name": axis.name,
            "step": axis.step,
            "n_steps": axis.n_steps,
        }
        for axis in attempt.declared_axes
    ]


def _family_memory_payload(memory: FamilyMemory) -> dict[str, object]:
    """The full attempt memory for one structural family, JSON-shaped.

    ADDITIVE alongside `prior_attempts`, never a replacement for it:
    that key is the Slice-5 contract every existing caller already
    parses, and rewriting it in place would break them for no gain.
    This key carries what `prior_attempts` cannot -- the trial count
    that feeds the multiple-testing correction, the stage each rejection
    happened at, and the grid coverage already spent.

    `trial_count_for_deflation` is a DIFFERENT NUMBER from
    `prior_trial_count`, not that count plus one: it sums each attempt's
    parameter configurations, so a family with one 625-cell sweep
    reports 626 against a `prior_trial_count` of 1. Both are published
    because they answer different questions -- how many times this
    STRUCTURE was registered, versus how many parameter settings were
    evaluated (see `FamilyMemory.deflation_trial_count`).

    ONE FIELD APPEARS TWICE IN THIS RESPONSE WITH TWO SPELLINGS, and it
    is deliberate rather than an oversight. `prior_attempts[i].
    failure_stage` is the raw column, because that list is the frozen
    Slice-5 contract and rewriting it would break every existing
    consumer. `family_memory.attempts[i].failure_stage` is allow-listed
    and normalised, because this key is new and a free-text field beside
    a classified one is the gap a future writer walks through. A stored
    `" SMOKE "` therefore reads as `" SMOKE "` in the first and `smoke`
    in the second; free text reads verbatim in the first and `null` in
    the second. Prefer the `family_memory` copy. The column has no
    production writer today, so nothing is choosing between them yet."""
    return {
        "prior_trial_count": memory.prior_trial_count,
        "trial_count_for_deflation": memory.deflation_trial_count,
        "approved_count": memory.approved_count,
        "rejected_count": memory.rejected_count,
        "generation_failed_count": memory.generation_failed_count,
        "unfinished_count": memory.unfinished_count,
        "measured_count": memory.measured_count,
        "is_saturated": memory.is_saturated,
        "declared_axis_names": list(memory.declared_axis_names),
        "swept_axis_names": list(memory.swept_axis_names),
        "attempts": [
            {
                "design_id": attempt.design_id,
                "campaign_id": attempt.campaign_id,
                "campaign_train_start_utc": attempt.campaign_train_start_utc,
                "campaign_train_end_utc": attempt.campaign_train_end_utc,
                "generation_outcome": attempt.generation_outcome,
                "failure_stage": attempt.failure_stage,
                "candidate_id": attempt.candidate_id,
                "candidate_state": attempt.candidate_state,
                "rejected_from_state": attempt.rejected_from_state,
                "rejected_at_stage": attempt.rejected_at_stage,
                "reached_optimization": attempt.reached_optimization,
                "optimization_passes": attempt.optimization_passes,
                "declared_grid_points": attempt.declared_grid_points,
                "recorded_at": attempt.recorded_at,
                "declared_axes": _declared_axis_payload(attempt),
            }
            for attempt in memory.attempts
        ],
    }


def register_strategy_design(
    workspace: AuthoringWorkspace,
    *,
    design: StrategyDesign | Mapping[str, object],
    design_id: str,
    campaign_id: int,
    created_at_utc: str,
    request_id: str | None = None,
    authored_revision: AuthoredRevisionBinding | None = None,
) -> dict[str, object]:
    """Register a new design's authoring workspace: validate -> get-
    precheck -> scaffold (filesystem, idempotent) -> draft (DB, the
    write-once commit point) -- strictly in that order (design-
    slice4b-i.md § "Ordering + cleanup").

    Change `rtb-flow-generation-front`, Slice 5 (design-slice5.md § 6.1):
    right after `validate_strategy_design_for_registration()` (where
    `strategy_design` is known shape-and-policy-valid), this also
    computes the design's
    advisory STRUCTURAL fingerprint (`rtb.flow.fingerprint.
    strategy_fingerprint()`) and, BEFORE this design's own row is
    drafted, looks up any PRIOR `strategy_designs` rows sharing that
    fingerprint (`StrategyDesignRepository.prior_attempts_for()`) --
    querying before drafting means the just-registered design can never
    appear in its own `prior_attempts` (self-exclusion by ordering, not
    a post-filter). This is PURELY ADVISORY: a match never blocks, never
    raises, and never changes registration's own outcome -- it is
    surfaced as data in the returned `prior_attempts` list, which is
    `[]` when there is no prior match.

    1. Parse+shape-validate `design` into a `StrategyDesign` (pydantic;
       a shape error raises `pydantic.ValidationError` UNCHANGED -- the
       MCP adapter maps it to a structured failure, this function never
       catches it).
    2. `validate_strategy_design_for_registration()` -- Slice-1 semantic
       policy PLUS the admission-only rules (R2-B, CRITICAL, design-
       round2.md § R2-B: B1's tolerance ceiling, B3's risk envelope,
       B5's contradictory expectations) that must gate FIRST
       registration but never re-fire against an already-registered
       design read back from storage. Pure, no side effect yet. Raises
       a `DesignValidationError` subclass fail-closed.
    3. Verify `design_id` is a safe slug -- else `WorkspacePathError`.
    4. Get-precheck (fail-closed, MUST run before scaffold):
       `StrategyDesignRepository(conn).get(design_id)` -- if a row
       ALREADY exists, raise `DesignRegistrationError` immediately,
       before `scaffold_project()` ever runs. `scaffold_project()`
       clears any stale `Experts/<design_id>.mq5` on every call, so
       calling it unconditionally on a retry would destroy authored
       content `write_project_file()` wrote since the first
       registration. Authored content can only exist once a DRAFTED row
       exists (`write_project_file()` requires DRAFTED -- step 9 of its
       own docstring), so a pre-existing row here implies authored
       content may exist, and refusing BEFORE scaffold preserves it;
       conversely, scaffold only ever runs below when no row exists yet,
       so no authored content could exist to destroy.
    5. `scaffold_project()` -- idempotent, byte-deterministic. Raises
       `KernelIntegrityError`/`ProjectLayoutError` fail-closed; nothing
       is drafted if this step fails. `ProjectLayoutError` here is
       DELIBERATELY NOT rewrapped as this module's own `WorkspacePathError`
       (round 3, cross-agent Judgment Day, parent-verification follow-up,
       design.md § D4 correction) even though every OTHER path-shape
       refusal in this module raises `WorkspacePathError` -- this was
       already the documented contract before that round (an unsafe
       `candidate_id` shape or a missing kernel file already raised
       `ProjectLayoutError` through this exact call path); the C3 fix
       (a junctioned `workspace_root`) only adds ONE MORE trigger for
       the SAME pre-existing, already-propagating exception type, never a
       new undocumented one. The MCP boundary (`rtb.mcp.authoring`)
       already catches the broad `FlowError` ancestor both error types
       share, not `WorkspacePathError` specifically, so no raw exception
       ever crosses regardless of which of the two types fires.
    6. `StrategyDesignRepository(conn).prior_attempts_for(fingerprint)` --
       read-only, BEFORE the draft insert below (Slice 5, self-exclusion
       by ordering).
    7. `StrategyDesignRepository(conn).draft(..., fingerprint=
       fingerprint)` -- the DRAFTED row, the durable identity claim. A
       duplicate `design_id` or an inactive campaign raises
       `sqlite3.IntegrityError` (the migration-015 insert-origin
       triggers), wrapped here as `DesignRegistrationError`. (The
       get-precheck in step 4 already catches the ordinary
       duplicate-retry case before scaffold runs; this remaining catch
       is for a genuine TOCTOU/race between the precheck and the draft
       insert.)

    Change `strategy-attempt-memory` adds ONE key, `family_memory`
    (`rtb.storage.attempt_memory`), read at the same pre-draft point and
    for the same self-exclusion reason. It carries what `prior_attempts`
    structurally cannot: the trial count that feeds
    `rtb.analytics.sharpe.deflated_sharpe_ratio()`, the stage each prior
    rejection happened at, and the parameter windows already swept.
    COVERAGE only -- it names where the search has been, never what it
    measured there, and the tables holding measurements are absent from
    that module's queries by construction.

    Returns `{"design_id", "workspace_dir", "status": "DRAFTED",
    "prior_attempts": [...], "family_memory": {...}}` --
    `prior_attempts` is `[]` when no prior
    same-fingerprint design exists; registration proceeds regardless of
    its contents (advisory, never blocks).

    Rationale for this exact order (design-slice4b-i.md § "Ordering +
    cleanup"): the DB DRAFTED row is the authoritative, write-once
    identity; the workspace is regenerable forensic scratch. If scaffold
    succeeds but draft fails, no authoritative row exists -- a retry
    with the same `design_id` re-scaffolds byte-identically and
    re-drafts. Draft-succeeds-scaffold-fails is impossible in this
    order, since scaffold always runs first (relative to draft) -- and
    the step-4 get-precheck ensures scaffold itself never runs again
    once a row already exists, so a retry can never clobber authored
    workspace content."""
    if authored_revision is not None and (
        not isinstance(authored_revision, AuthoredRevisionBinding)
        or authored_revision.design_id != design_id
        or authored_revision.campaign_id != campaign_id
    ):
        raise DesignRegistrationError("authored revision target does not match registration")
    strategy_design = StrategyDesign.model_validate(design)
    validate_strategy_design_for_registration(strategy_design)
    fingerprint = strategy_fingerprint(strategy_design)

    if not _DESIGN_ID_PATTERN.fullmatch(design_id):
        raise WorkspacePathError(
            f"design_id {design_id!r} is not a safe path segment -- must match "
            f"{_DESIGN_ID_PATTERN.pattern!r}"
        )

    reject_symlinked_design_root(workspace.workspace_root, design_id, error_type=WorkspacePathError)

    # Keep these imports function-local to avoid the requests.models -> flow.models ->
    # flow.__init__ -> authoring startup cycle, but load them before the DB transaction.
    from rtb.requests.models import ResearchRequestStage
    from rtb.requests.repository import ResearchRequestRepository

    with transaction(workspace.conn):
        request_repository = ResearchRequestRepository(workspace.conn)
        if request_id is not None:
            try:
                request_record = request_repository.get_for_campaign(campaign_id, request_id)
            except KeyError:
                raise DesignRegistrationError(
                    "request_id is unavailable for the supplied campaign"
                ) from None
            if request_record.stage is not ResearchRequestStage.READY_FOR_AUTHORING:
                raise DesignRegistrationError(
                    f"request_id {request_id!r} is at {request_record.stage.value}, not "
                    "READY_FOR_AUTHORING"
                )
            if request_record.design_json is None:
                raise DesignRegistrationError(
                    f"request_id {request_id!r} has no immutable strategy design"
                )
            request_design = StrategyDesign.model_validate_json(request_record.design_json)
            if request_design.model_dump(mode="json") != strategy_design.model_dump(mode="json"):
                raise DesignRegistrationError(
                    "registered design differs from the request's immutable strategy design"
                )
            if request_record.design_id not in (None, design_id):
                raise DesignRegistrationError(
                    f"request_id {request_id!r} already attributes design_id "
                    f"{request_record.design_id!r}"
                )

        if StrategyDesignRepository(workspace.conn).get(design_id) is not None:
            raise DesignRegistrationError(
                f"design_id {design_id!r} is already registered -- refusing to re-scaffold "
                "(which would destroy any authored workspace content) before drafting"
            )

        project_dir = scaffold_project(
            strategy_design,
            candidate_id=design_id,
            workspace_root=workspace.workspace_root,
            kernel_root=workspace.kernel_root,
        )

        prior_attempts = StrategyDesignRepository(workspace.conn).prior_attempts_for(fingerprint)
        family_memory = AttemptMemoryRepository(workspace.conn).family_memory(fingerprint)

        try:
            StrategyDesignRepository(workspace.conn).draft(
                campaign_id=campaign_id,
                design_id=design_id,
                design_json=strategy_design.model_dump_json(),
                created_at_utc=created_at_utc,
                fingerprint=fingerprint,
            )
            if authored_revision is not None:
                AuthoredRevisionRepository(workspace.conn).bind(authored_revision)
            if request_id is not None:
                request_repository.bind_design_attribution(request_id, design_id)
        except sqlite3.IntegrityError as exc:
            known = (
                "strategy_designs are append-only: a row with this identity already exists",
                "strategy_designs insert requires the referenced campaign to be ACTIVE",
            )
            if str(exc) in known or request_id is not None:
                raise DesignRegistrationError(
                    f"could not atomically register design_id {design_id!r}: {exc}"
                ) from exc
            raise

    result: dict[str, object] = {
        "design_id": design_id,
        "workspace_dir": str(project_dir),
        "status": "DRAFTED",
        "prior_attempts": [_prior_attempt_payload(record) for record in prior_attempts],
        "family_memory": _family_memory_payload(family_memory),
    }
    if request_id is not None:
        result["request_id"] = request_id
    return result


def pre_mint_structural_complexity_preview(
    design: StrategyDesign, *, campaign: Campaign
) -> dict[str, object]:
    """Return the read-only complexity portion of the later mint check.

    The score is calculated by the same public structural formula used by
    compute_campaign_usage().  This is advisory only: minting still
    recomputes full usage and calls enforce_campaign_limits().
    """
    calculated = strategy_complexity(design)
    maximum = CampaignLimits.from_mapping(campaign.limits).max_strategy_complexity_score
    relation = "below" if calculated < maximum else "equal" if calculated == maximum else "above"
    return {
        "status": "available",
        "calculated": calculated,
        "maximum": maximum,
        "relation": relation,
        "explanation": "Calculated from the same structural formula enforced at mint.",
    }


def check_prior_attempts(
    workspace: AuthoringWorkspace,
    *,
    design: StrategyDesign | Mapping[str, object],
    campaign: Campaign | None = None,
    sources_path: Path | None = None,
    repo_root: Path | None = None,
    operational_db_path: Path | None = None,
) -> dict[str, object]:
    """PURELY ADVISORY, read-only anti-repetition check (change
    `rtb-flow-generation-front`, Slice 5, design-slice5.md § 6.2): parse
    `design` into a `StrategyDesign` (SHAPE only -- `pydantic.
    model_validate`, deliberately NOT `validate_strategy_design()`'s
    semantic policy layer, so an operator can check a rough/early design
    BEFORE investing in making it policy-clean, which is exactly when
    anti-repetition is most valuable), compute its structural
    fingerprint, and look up any PRIOR `strategy_designs` rows sharing
    it.

    Never registers, never drafts, never writes to the filesystem or the
    database -- a pure read. Never raises on a match; a match is only
    ever data in the returned `prior_attempts` list. Clock-free: unlike
    `register_strategy_design()`, this writes nothing, so it takes no
    `created_at_utc`.

    Returns `{"fingerprint": "<64-char hex>", "prior_attempts": [...],
    "family_memory": {...}}`. `family_memory` is change
    `strategy-attempt-memory`'s addition and is what makes this tool
    worth calling BEFORE authoring rather than after: it reports how many
    times this structural family has been tried, how those attempts
    ended, and which parameter windows their campaigns already swept --
    coverage, never the measurements taken there."""
    strategy_design = StrategyDesign.model_validate(design)
    fingerprint = strategy_fingerprint(strategy_design)
    prior_attempts = StrategyDesignRepository(workspace.conn).prior_attempts_for(fingerprint)
    family_memory = AttemptMemoryRepository(workspace.conn).family_memory(fingerprint)
    result: dict[str, object] = {
        "fingerprint": fingerprint,
        "prior_attempts": [_prior_attempt_payload(record) for record in prior_attempts],
        "family_memory": _family_memory_payload(family_memory),
    }
    if sources_path is not None:
        if repo_root is None:
            raise ValueError("repo_root is required with sources_path")
        from rtb.flow.prior_sources import read_prior_sources

        result["cross_source"] = read_prior_sources(
            workspace.conn, fingerprint, family_memory, registry=Path(sources_path),
            operational_db_path=operational_db_path,
            repo_root=Path(repo_root),
        )
    if campaign is not None:
        result["pre_mint_structural_complexity"] = pre_mint_structural_complexity_preview(
            strategy_design, campaign=campaign
        )
    return result


def list_project_files(workspace: AuthoringWorkspace, *, design_id: str) -> dict[str, object]:
    """Walk the design's whole (confined) workspace and return every
    file's path relative to `design_root`, sorted for determinism.
    Whole-workspace, not narrowed to `Experts/` -- forensic inspection
    of kernel copies, `params.json`, manifests, and generated sources
    alike (design-slice4b-i.md § "Read/list scope", Open Question
    resolved: keep whole-workspace reads)."""
    design_root, _ = _resolve_design_root_for_read(workspace, design_id)
    files = sorted(
        path.relative_to(design_root).as_posix()
        for path in design_root.rglob("*")
        if path.is_file()
    )
    return {"files": files}


def _resolve_read_target(
    workspace: AuthoringWorkspace, *, design_id: str, relpath: str
) -> Path:
    """Resolve one confined READ target: the file `relpath` names inside
    the design's own workspace, already shape-checked and
    realpath-contained under `design_root`.

    Shared by `read_project_file()` and `read_project_file_bytes()` so the
    two readers cannot disagree about WHAT a permitted read is -- the text
    reader and the byte reader exist because they decode differently, not
    because their confinement differs. The messages are the ones the text
    reader has always raised, so every pinned diagnostic is unchanged."""
    design_root, resolved_design_root = _resolve_design_root_for_read(workspace, design_id)

    _validate_relpath_shape(relpath)

    target = design_root / relpath
    resolved_target = Path(os.path.realpath(str(target)))
    if not resolved_target.is_relative_to(resolved_design_root):
        raise WorkspacePathError(
            f"relpath {relpath!r} resolves to {resolved_target}, outside the design's own "
            f"workspace {resolved_design_root}; refusing"
        )
    if not target.is_file():
        raise ProjectFileNotFoundError(
            f"no file found at relpath {relpath!r} under design_id {design_id!r}'s workspace"
        )
    return target


def read_project_file(
    workspace: AuthoringWorkspace, *, design_id: str, relpath: str
) -> dict[str, object]:
    """Read one file's UTF-8 text from the design's own (confined)
    workspace. Same shape-check + realpath-containment discipline as
    `write_project_file()`'s steps 4-5, but resolved under the WHOLE
    `design_root` rather than only `Experts/`."""
    snapshot = read_project_file_snapshot(workspace, design_id=design_id, relpath=relpath)
    return {"relpath": relpath, "content": snapshot["content"]}


def read_project_file_snapshot(
    workspace: AuthoringWorkspace, *, design_id: str, relpath: str
) -> dict[str, object]:
    """Hash raw bytes and decode universal-newline text from ONE confined read."""
    snapshot = read_project_file_bytes(workspace, design_id=design_id, relpath=relpath)
    raw = snapshot["content"]
    content = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    return {"relpath": relpath, "content": content,
            "source_sha256": hashlib.sha256(raw).hexdigest()}


def read_project_file_bytes(
    workspace: AuthoringWorkspace, *, design_id: str, relpath: str
) -> dict[str, object]:
    """Read one file's RAW BYTES from the design's own (confined) workspace.

    The BYTE-exact sibling of `read_project_file()`, and the difference is
    the whole reason it exists rather than being a convenience wrapper:
    `Path.read_text()` applies UNIVERSAL NEWLINE translation, so a file on
    disk holding `\r\n` reads back as `\n` and a text comparison against the
    bytes that were written reports "identical" for content that is not.
    A caller comparing a confined workspace read against a digest of exact
    bytes -- which is what confined library materialization does, to decide
    whether a retry is a verified no-op -- must therefore compare BYTES.

    Confinement is NOT re-implemented here: the same
    `_resolve_read_target()` the text reader uses owns the shape check, the
    realpath containment and the not-a-file refusal. This function adds no
    path construction of its own, so it cannot admit a location the text
    reader would refuse."""
    target = _resolve_read_target(workspace, design_id=design_id, relpath=relpath)

    return {"relpath": relpath, "content": target.read_bytes()}


def write_project_file(
    workspace: AuthoringWorkspace, *, design_id: str, relpath: str, content: str
) -> dict[str, object]:
    """Write `content` (runtime data -- caller-supplied entry/exit logic
    text, NEVER a source literal this module itself defines) to
    `design_root/Experts/<relpath>`, confined by the full write-sandbox
    algorithm (design-slice4b-i.md § "write_project_file -- the first
    write-capable MCP tool").

    NOTE THE ASYMMETRY, it is real and load-bearing: `relpath` is
    EXPERTS-RELATIVE here, while `list_project_files()` returns and
    `read_project_file()` accepts DESIGN-ROOT-RELATIVE paths. The same
    authored source is therefore `"<strategy_id>.mq5"` to this function
    and `"Experts/<strategy_id>.mq5"` to those two. A path handed back by
    `list_project_files()` can NOT be fed straight into this function,
    and callers kept doing exactly that -- see step 4b, which now refuses
    it instead of silently writing somewhere unreachable.

    Runtime order:

    1. `design_id` safe-slug check.
    2. `design_root` resolved + realpath-contained under
       `workspace_root`; must already exist (register must have
       scaffolded it) -- else `WorkspacePathError`.
    3. `write_base = design_root / "Experts"`, realpath'd.
    4. Reject an absolute/drive-qualified/`..`/`:`-containing `relpath`
       (cheap shape layer, `_validate_relpath_shape`).
    4b. Reject a `relpath` carrying ANY directory component -- the write
       target must be a bare filename. Cheap shape layer too, but NOT
       the first thing in this call to touch the filesystem: steps 1-3
       above already ran `os.path.islink`/`isjunction` (via
       `reject_symlinked_design_root`), two `os.path.realpath()` calls
       and an `is_dir()` stat resolving `design_root`, plus a third
       `realpath()` computing `resolved_write_base` -- all before this
       guard runs. The true, narrower property this guard buys: `relpath`
       ITSELF is never joined onto a path, stat'd, mkdir'd, or written
       before this guard fires -- no filesystem call in this function
       ever touches a path built from THIS `relpath` until the guard
       below has passed. See the inline comment for the finding this
       closes and why it lives here rather than in the shared
       `_validate_relpath_shape()` (which `read_project_file()` also
       uses, and read legitimately takes nested paths).
    5. Resolve `target`; require it realpath-resolves under
       `write_base` -- this single check also catches any symlink
       component resolving outside.
    6. Reject if `target` itself, `write_base` itself, or any EXISTING
       ancestor between `write_base` and `target`, is a symlink.
    7. Kernel-integrity guard (belt-and-braces): assert `target` is not
       under `design_root/Include` -- structurally unreachable already
       given step 5, but made explicit.
    8. Reject a `relpath` that resolves to `write_base` itself (an
       empty or `.` `relpath`) or to any EXISTING directory -- else
       `target.write_text/write_bytes(...)` would raise an unhandled
       `IsADirectoryError` (an `OSError`, not a `FlowError`) instead of
       a typed, boundary-safe error.
    9. Lifecycle coupling (fail-closed), checked BEFORE the actual
       write: the design's `strategy_designs` row must exist and be
       `DRAFTED` -- else `DesignRegistrationError`. A finalized
       (`GENERATED`/`GENERATION_FAILED`) or never-registered design can
       never have its workspace mutated.
    10. `mkdir(parents=True, exist_ok=True)` + `write_bytes(...)`, no
        clock.

    Returns `{"relpath", "bytes_written"}`."""
    design_root, _ = _resolve_design_root_for_write(workspace, design_id)

    write_base = design_root / "Experts"
    resolved_write_base = Path(os.path.realpath(str(write_base)))

    _validate_relpath_shape(relpath)

    # Step 4b -- the write target must be a BARE FILENAME.
    #
    # The finding this closes: `write_project_file(relpath=
    # "Experts/<strategy_id>.mq5")` used to return a SUCCESS payload
    # (`{"relpath": ..., "bytes_written": 3641}`) while writing to
    # `<design_root>/Experts/Experts/<strategy_id>.mq5` -- a location
    # NOTHING in this codebase ever reads. Every existing guard passed
    # honestly: containment holds (`Experts/Experts/x.mq5` genuinely IS
    # under `Experts/`), the step-8b `.mq5` allowlist holds, and step
    # 10's `mkdir(parents=True, exist_ok=True)` obligingly created the
    # nested directory. The next pipeline step then raised
    # `SourceArtifactMissingError ... write_project_file must run
    # first`, blaming the caller for a tool that had just reported
    # success. The channel is the base asymmetry documented above:
    # `list_project_files`/`read_project_file` hand the caller the
    # string `"Experts/<name>.mq5"`, and that string is precisely what
    # this function must not accept.
    #
    # Why refusing EVERY directory component is the right rule rather
    # than special-casing a leading `Experts/`: it is this module's own
    # stated invariant, already written into step 8b -- "generated
    # projects are one single statically-analysed translation unit, so
    # no other file may be authored". A single translation unit at a
    # fixed location has no legitimate use for a subdirectory, and
    # today every nested path silently produces an unreachable file.
    #
    # This lives HERE and deliberately NOT in `_validate_relpath_shape()`:
    # that helper is shared with `read_project_file()`, where nested
    # paths (`Experts/MyEA.mq5`, `Include/RTB/StrategyContext.mqh`) are
    # exactly what the tool is for.
    #
    # Both path flavours are consulted, mirroring
    # `_validate_relpath_shape()`'s own convention: on Windows a
    # backslash is a separator too, so `"Experts\\MyEA.mq5"` is a single
    # segment to `PurePosixPath` while `write_base / relpath` below
    # would still resolve it into a subdirectory.
    if PurePosixPath(relpath).parent != PurePosixPath(".") or PureWindowsPath(
        relpath
    ).parent != PureWindowsPath("."):
        raise WorkspacePathError(
            f"relpath {relpath!r} must be a bare filename with no directory component. "
            f"write_project_file resolves relpath under the design's own Experts/ "
            f"directory ({write_base}), which is ALREADY the write base -- so an "
            f"'Experts/'-prefixed value writes to Experts/Experts/... , a location no "
            f"other tool in this codebase reads. Note the asymmetry: list_project_files "
            f"and read_project_file speak paths relative to the DESIGN ROOT (hence the "
            f"'Experts/' prefix they return and accept), write_project_file speaks paths "
            f"relative to Experts/. Pass {PureWindowsPath(relpath).name!r} instead."
        )

    target = write_base / relpath
    resolved_target = Path(os.path.realpath(str(target)))
    if not resolved_target.is_relative_to(resolved_write_base):
        raise WorkspacePathError(
            f"relpath {relpath!r} resolves to {resolved_target}, outside the design's own "
            f"write base {resolved_write_base}; refusing"
        )

    if _is_symlink_or_junction(target):
        raise WorkspacePathError(f"refusing to write through symlink target {target}")
    _check_no_symlink_ancestor(target, base=write_base, error_type=WorkspacePathError)

    # Kernel-integrity guard (belt-and-braces, step 7): structurally
    # unreachable already since write_base is Experts/ (a sibling of
    # Include/, never an ancestor of it) and step 5 already contained
    # resolved_target under resolved_write_base -- this assertion makes
    # that intent unmissable rather than merely implicit.
    resolved_include_dir = Path(os.path.realpath(str(design_root / "Include")))
    if resolved_target.is_relative_to(resolved_include_dir):
        raise WorkspacePathError(
            f"refusing to write {resolved_target} -- resolves under the audited kernel "
            f"directory {resolved_include_dir}"
        )

    # Step 8: a `relpath` of "" or "." resolves `target` to `write_base`
    # itself (an EXISTING directory); any other `relpath` that resolves
    # to an existing directory is equally not a writable file target.
    # `read_project_file()` already guards the read-side equivalent with
    # `target.is_file()` -- this is the write-side counterpart. Without
    # this guard, `target.write_bytes(...)` below would raise an
    # unhandled `IsADirectoryError` (an `OSError`, NOT a `FlowError`),
    # letting a raw exception cross the MCP tool boundary.
    if resolved_target == resolved_write_base or target.is_dir():
        raise WorkspacePathError(
            f"relpath {relpath!r} resolves to a directory ({resolved_target}); "
            "write_project_file requires a file target"
        )

    # Step 8b: extension allowlist. The static validator
    # (`rtb.flow.staticcheck.run_static_checks`) analyses exactly ONE
    # `.mq5` text, so any OTHER source file written here would reach the
    # compiler having passed through no check at all -- a `.mqh` helper
    # holding a trade-mutation call, or a file shadowing an audited
    # kernel header by name, were both reachable while this tool
    # accepted any extension. This also stops the compiled `.ex5`
    # (a sibling of the `.mq5` inside this very write base) from being
    # overwritten with bytes no compiler produced.
    if PurePosixPath(relpath).suffix != _WRITABLE_SUFFIX:
        raise WorkspacePathError(
            f"relpath {relpath!r} must name a {_WRITABLE_SUFFIX} file: generated projects are "
            "one single statically-analysed translation unit, so no other file may be authored"
        )

    content_bytes = content.encode("utf-8")
    with transaction(workspace.conn):
        # Re-read while owning the shared write lock: a concurrent finalizer
        # cannot change DRAFTED status between this validation and the write.
        record = StrategyDesignRepository(workspace.conn).get(design_id)
        if record is None or record.status != "DRAFTED":
            raise DesignRegistrationError(
                f"design_id {design_id!r} has no DRAFTED strategy_designs row -- writes are only "
                "allowed while a design is DRAFTED"
            )
        try:
            StrategyLibraryPendingReuseRepository(workspace.conn).require_no_reuse_source_write(
                design_id
            )
        except StrategyLibraryConflictError as exc:
            raise DesignRegistrationError(str(exc)) from exc
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content_bytes)

    return {"relpath": relpath, "bytes_written": len(content_bytes)}


class ProjectSourceConflictError(WorkspacePathError):
    """The exclusive create found the design's own source OCCUPIED.

    Raised by `write_project_file_exclusive()` when `O_CREAT|O_EXCL` refused the
    create AND the confined read did not return exactly the bytes this call was
    asked to write -- either because the destination holds different bytes, or
    because it could not be read at all (it vanished, or resolves through a
    component the confined reader refuses). Both cases are the same decision:
    this call may not write, and may not claim the destination is its content.

    A SUBCLASS OF `WorkspacePathError`, and the type is the whole reason it
    exists rather than a bare `WorkspacePathError`: a calling service must
    report "the destination already holds different bytes and was not
    overwritten" -- a fact about the DESIGN's own file -- differently from the
    path-shape and containment refusals its siblings raise, and both are
    `FlowError`s that must never cross a tool boundary as an `OSError`. Byte
    equality is deliberately NOT an error: identical bytes are a verified no-op
    and return normally, which is what makes a retry idempotent."""


@dataclass(frozen=True, slots=True)
class ProjectSourceWrite:
    """What `write_project_file_exclusive()` did, field by field.

    `created` is whether THIS call created the file; a verified no-op reports
    `False` with `bytes_written == 0`, so "nothing was written" is readable
    directly instead of being inferred from a byte count that a caller could
    mistake for a successful write of identical content. `content_sha256` is the
    digest of the bytes the call VERIFIED at the destination -- the bytes it
    created, or the identical pre-existing bytes it compared against -- so a
    caller can bind its own report to exactly what is on disk.
    """

    relpath: str
    created: bool
    bytes_written: int
    content_sha256: str


# The OS's EXCLUSIVE create, spelled explicitly rather than through
# `Path.open("xb")` so the two properties that matter are visible:
#
# - `O_CREAT|O_EXCL` is the whole guard. POSIX requires the open to FAIL when
#   the path names a symlink (even a dangling one) rather than following it,
#   and Windows' `CREATE_NEW` fails against anything already present, reparse
#   points included -- so a destination that appears between the checks above
#   and this open is a refusal, never a silent replacement.
# - the mode is BINARY. Without it, a `\n`-only source would be written as
#   `\r\n` on Windows and the byte-exact digest a caller verifies against would
#   disagree with the bytes on disk.
#
# `O_NOFOLLOW` is added where the platform defines it (it does not on Windows,
# where `O_EXCL` already covers the same case): belt-and-braces on a POSIX host,
# no-op on the deployment platform.
_EXCLUSIVE_CREATE_FLAGS = (
    os.O_WRONLY
    | os.O_CREAT
    | os.O_EXCL
    | getattr(os, "O_BINARY", 0)
    | getattr(os, "O_NOFOLLOW", 0)
)


def _derived_source_relpath(record: StrategyDesignRecord) -> str:
    """`<strategy_id>.mq5` -- the ONE filename a design's own row names.

    Derived from the row's persisted document rather than taken from a caller,
    which is what makes "no caller path" structural instead of promised: there
    is no parameter to get wrong and no base asymmetry to resolve. A row whose
    document is not constructible cannot yield a name, and answering that with
    a guess (or with the `design_id`) would write a file no design declares, so
    it is refused.

    The bare-filename and `.mq5` re-checks below hold even though
    `StrategyDesign.strategy_id`'s own slug admits neither a separator nor
    another extension: they keep those two properties of THIS module's contract,
    so a later relaxation of the model's pattern cannot turn them into an
    escape."""
    try:
        design = StrategyDesign.model_validate_json(record.design_json)
    except (ValueError, TypeError) as exc:
        raise WorkspacePathError(
            f"the DRAFTED strategy_designs row for {record.design_id!r} does not hold a "
            f"constructible design document ({type(exc).__name__}), so the source filename "
            "that design owns cannot be derived; refusing rather than writing a name no "
            "design declares"
        ) from exc
    relpath = f"{design.strategy_id}{_WRITABLE_SUFFIX}"
    if PurePosixPath(relpath).parent != PurePosixPath(".") or PureWindowsPath(
        relpath
    ).parent != PureWindowsPath("."):
        raise WorkspacePathError(
            f"design {record.design_id!r} derives source name {relpath!r}, which is not a bare "
            "filename; an authored source is exactly one translation unit under the design's "
            "own Experts/ directory"
        )
    if PurePosixPath(relpath).suffix != _WRITABLE_SUFFIX:
        raise WorkspacePathError(
            f"design {record.design_id!r} derives source name {relpath!r}, which does not end "
            f"in {_WRITABLE_SUFFIX}: generated projects are one single statically-analysed "
            "translation unit, so no other file may be authored"
        )
    return relpath


def _confined_destination_bytes(
    workspace: AuthoringWorkspace, *, design_id: str, relpath: str
) -> bytes:
    """The bytes ALREADY at the derived destination, through the confined reader.

    `ProjectSourceConflictError` rather than a propagated read error: the caller
    already knows the destination is occupied (the exclusive create said so), and
    what it needs to learn is that the content could NOT be confirmed as its own
    -- a vanished file, an unreadable one and an escaping one are the same
    decision here, and none of them may be answered with a write.

    The design-root-relative `Experts/<name>` spelling is the READ surface's own
    convention (`list_project_files`/`read_project_file`), not a second path join
    with its own containment rules; this prefix is the only reason the two
    surfaces can be spoken to in one function."""
    try:
        document = read_project_file_bytes(
            workspace, design_id=design_id, relpath=f"Experts/{relpath}"
        )
    except FlowError as exc:
        raise ProjectSourceConflictError(
            f"the destination {relpath!r} of design_id {design_id!r} could not be read back "
            f"through the confined reader ({type(exc).__name__}), so it cannot be confirmed "
            "as the content this call was asked to write; no write was performed"
        ) from exc
    except (OSError, UnicodeError, ValueError, TypeError) as exc:
        raise ProjectSourceConflictError(
            f"the destination {relpath!r} of design_id {design_id!r} could not be read back "
            f"({type(exc).__name__}), so it cannot be confirmed as the content this call was "
            "asked to write; no write was performed"
        ) from exc
    existing = document.get("content")
    if not isinstance(existing, bytes):
        raise ProjectSourceConflictError(
            f"the confined read of {relpath!r} under design_id {design_id!r} did not return "
            "file bytes, so the destination cannot be compared with the content this call was "
            "asked to write; no write was performed"
        )
    return existing


def write_project_file_exclusive(
    workspace: AuthoringWorkspace,
    *,
    design_id: str,
    content: str,
    pending_reuse: tuple[str, str, str] | None = None,
) -> ProjectSourceWrite:
    """Create the design's OWN `Experts/<strategy_id>.mq5`, or write nothing.

    The bounded, confined, NON-REPLACING sibling of `write_project_file()` -- see
    this module's docstring for why the two are separate functions and why
    `write_project_file()` is unchanged. "Bounded" is literal: exactly ONE
    exclusive create is attempted, there is no retry loop, and no code path in
    this function removes, truncates or replaces a file that already exists.

    IT TAKES NO PATH. The destination is `<strategy_id>.mq5` derived from the
    `strategy_designs` row this call re-reads inside the shared write lock (the
    same DRAFTED re-read `write_project_file()`'s step 9 performs, and for the
    same reason: a concurrent finalizer must not be able to finalize between the
    lifecycle check and the create). A caller cannot name a location, a
    subdirectory or an extension, so the `Experts/`-prefix asymmetry that
    `write_project_file()`'s step 4b exists to catch is not expressible here.

    Runtime order, and the two places it deliberately differs from
    `write_project_file()` are marked:

    1. `design_id` safe-slug check + `design_root` realpath-contained under
       `workspace_root` and already scaffolded -- the same shared guard.
    2. `write_base = design_root / "Experts"`, realpath'd -- the same namespace
       every authored byte lives in.
    3. Inside the write lock: the `strategy_designs` row must exist and be
       `DRAFTED` -- else `DesignRegistrationError`, exactly as the ordinary
       writer refuses it.
    4. (DIFFERENCE) `relpath` is DERIVED from that row, not accepted, and is
       shape-checked, bare-filename-checked and `.mq5`-checked.
    5. The same write-sandbox path guards the ordinary writer applies: realpath
       containment under the resolved write base, no symlink/junction at the
       target, no symlink/junction on any existing ancestor between the write
       base and the target, never under `Include/`, and never a directory.
    6. (DIFFERENCE) The OS is asked to CREATE the file exclusively. If it
       already exists, the destination is read back through the confined reader
       and compared BYTE for byte: identical bytes return a verified no-op with
       `created=False`, and anything else raises `ProjectSourceConflictError`
       having written nothing.

    A residual, disclosed rather than papered over: a write that fails midway
    (a full disk, say) can leave a PARTIAL file, and this function does not
    delete it -- deleting is not this module's job and the next call must never
    treat a partial file as replaceable. The next call therefore refuses that
    destination by the same byte comparison, and removing the file is a
    deliberate operator act. That is strictly better than the alternative where
    the retry silently overwrites whatever it finds."""
    design_root, _ = _resolve_design_root_for_write(workspace, design_id)

    write_base = design_root / "Experts"
    resolved_write_base = Path(os.path.realpath(str(write_base)))
    content_bytes = content.encode("utf-8")

    with transaction(workspace.conn):
        # Re-read while owning the shared write lock, exactly as
        # `write_project_file()` does: a concurrent finalizer cannot change
        # DRAFTED status between this validation and the create. The row is also
        # what NAMES the destination, so it is read before any path is built.
        record = StrategyDesignRepository(workspace.conn).get(design_id)
        if record is None or record.status != "DRAFTED":
            raise DesignRegistrationError(
                f"design_id {design_id!r} has no DRAFTED strategy_designs row -- writes are only "
                "allowed while a design is DRAFTED"
            )
        relpath = _derived_source_relpath(record)
        library = StrategyLibraryPendingReuseRepository(workspace.conn)
        try:
            if pending_reuse is None:
                library.require_no_reuse_source_write(design_id)
            else:
                version_id, manifest_sha256, source_sha256 = pending_reuse
                if hashlib.sha256(content_bytes).hexdigest() != source_sha256:
                    raise StrategyLibraryConflictError(
                        "exclusive materialization bytes do not match the pending source digest"
                    )
                library.require_reuse_marker_write_authority(
                    design_id=design_id,
                    version_id=version_id,
                    manifest_sha256=manifest_sha256,
                    source_sha256=source_sha256,
                )
        except StrategyLibraryConflictError as exc:
            raise DesignRegistrationError(str(exc)) from exc

        _validate_relpath_shape(relpath)
        if PurePosixPath(relpath).suffix != _WRITABLE_SUFFIX:
            raise WorkspacePathError(
                f"derived source name {relpath!r} must name a {_WRITABLE_SUFFIX} file: "
                "generated projects are one single statically-analysed translation unit, so no "
                "other file may be authored"
            )

        target = write_base / relpath
        resolved_target = Path(os.path.realpath(str(target)))
        if not resolved_target.is_relative_to(resolved_write_base):
            raise WorkspacePathError(
                f"derived source name {relpath!r} resolves to {resolved_target}, outside the "
                f"design's own write base {resolved_write_base}; refusing"
            )

        if _is_symlink_or_junction(target):
            raise WorkspacePathError(f"refusing to write through symlink target {target}")
        _check_no_symlink_ancestor(target, base=write_base, error_type=WorkspacePathError)

        resolved_include_dir = Path(os.path.realpath(str(design_root / "Include")))
        if resolved_target.is_relative_to(resolved_include_dir):
            raise WorkspacePathError(
                f"refusing to write {resolved_target} -- resolves under the audited kernel "
                f"directory {resolved_include_dir}"
            )

        if resolved_target == resolved_write_base or target.is_dir():
            raise WorkspacePathError(
                f"derived source name {relpath!r} resolves to a directory ({resolved_target}); "
                "write_project_file_exclusive requires a file target"
            )

        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            descriptor = os.open(str(target), _EXCLUSIVE_CREATE_FLAGS, 0o600)
        except FileExistsError:
            # The destination is occupied. It may be byte-identical content
            # written by an earlier sanctioned route -- a retry, or the same
            # bytes authored by hand -- and only a BYTE comparison may decide,
            # never the identity of whichever writer got there first.
            existing = _confined_destination_bytes(
                workspace, design_id=design_id, relpath=relpath
            )
            if existing != content_bytes:
                raise ProjectSourceConflictError(
                    f"design_id {design_id!r} already holds {relpath!r} with bytes that are not "
                    "the content this call was asked to write, and the exclusive create refused "
                    "to replace them; no write was performed"
                ) from None
            return ProjectSourceWrite(
                relpath=relpath,
                created=False,
                bytes_written=0,
                content_sha256=hashlib.sha256(existing).hexdigest(),
            )
        try:
            handle = os.fdopen(descriptor, "wb")
        except BaseException:
            # `os.fdopen` failing would otherwise leak an open descriptor for a
            # file this call just created.
            os.close(descriptor)
            raise
        with handle:
            handle.write(content_bytes)

    return ProjectSourceWrite(
        relpath=relpath,
        created=True,
        bytes_written=len(content_bytes),
        content_sha256=hashlib.sha256(content_bytes).hexdigest(),
    )
