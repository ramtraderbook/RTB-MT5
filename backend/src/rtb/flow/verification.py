"""Pure verify/mint domain for `rtb.flow` (change
`rtb-flow-generation-front`, Slice 4b-ii, design-slice4b-ii.md §§ "The
five tools" / "The context-injection seam").

Mirrors `rtb.flow.authoring`'s pure-domain / thin-adapter split:
`VerificationWorkspace` bundles the `sqlite3.Connection` + the two
filesystem roots every verify/mint function needs, and `VerificationDeps`
carries the terminal-backed effects (compile/smoke/diagnostic-backtest)
as injected `Callable` fields -- NO `mcp` import, NO wall clock, NO
randomness anywhere in this module. `verify_compile`/`verify_static`/
`verify_smoke`/`verify_semantic` each resolve a registered design's
frozen row + its own scaffolded workspace artifacts, run one verification
step, and return feedback DATA -- never raising for "the candidate
failed verification", only for a structural precondition (a missing
design row, a missing authored source, a missing compiled artifact, or
an infrastructure fault). In particular, this pure layer re-raises
`CompileLaunchError` unchanged; only the MCP adapter converts that
infrastructure error to the standard structured error envelope.

`freeze_and_mint` is the closing tool: it NEVER trusts a prior
`verify_static`/`verify_semantic` call -- it re-reads the CURRENT
authored source and re-derives both verdicts itself (the AUTHORITATIVE
re-run), then mints via `rtb.flow.minting.mint_generated_candidate` (the
SOLE sanctioned candidate writer) inside that writer's own atomic
transaction. Every fail branch -- a non-`DRAFTED` design, a missing
source/compiled artifact, an authoritative static FAIL, or an
authoritative semantic `REFUTED`/`INCONCLUSIVE` -- returns a structured
`{"status": "rejected", ...}` result and mints NOTHING; the design stays
`DRAFTED` so the operator can keep editing it (via `write_project_file`)
and re-freeze. Two further guards RAISE typed errors rather than
returning a `rejected` result (fix round): `StaleCompiledArtifactError`
(WARNING 3) when the pre-existing `.ex5`'s compiled-source sha256
sidecar -- written by `verify_compile()` on a successful compile -- is
missing or no longer matches the CURRENT `.mq5` source (an edit since
the last compile with no recompile), and `CampaignNotFoundError`
(WARNING 2) for an unknown `campaign_id`; neither mints anything. This
module issues no `candidates`/`transition_log`/`strategy_designs` SQL of
its own anywhere -- `mint_generated_candidate` is the only write path a
mint can ever take.

Every function in this module resolves a design's workspace artifacts
via the SAME slug + `os.path.realpath` + `is_relative_to` containment
discipline `rtb.flow.authoring` established: `design_id` is re-checked
against the safe-slug shape, and the resulting `design_root` must
resolve under `workspace_root`. `WorkspacePathError` (reused from
`rtb.flow.errors`, the same type `rtb.flow.authoring` raises) covers
that escape case here too.

Nothing in this module issues an MT5 trade-mutation call itself --
every operation described here is research compile/backtest computation
over an already-authored workspace, or a `candidates` row write via the
golden-hardened state machine, never an order/position surface. The
whole-tree structural source scan
(`backend/tests/test_permissions.py::TestNoTradeCapabilityExists`)
covers this file like every other file under `backend/src/rtb`."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from rtb.campaign.limits import CampaignUsage, CampaignUsageInputs
from rtb.campaign.manifest import hash_ea_source, validate_code_sha256
from rtb.flow.deps import (
    AuthoringInputMap,
    CompileProjectFn,
    VerificationDiagnosticBacktestFn,
    VerificationSmokeBacktestFn,
)
from rtb.flow.diagnostics import extract_signal_evals, parse_diagnostic_log
from rtb.flow.errors import (
    CampaignNotFoundError,
    CompiledArtifactMissingError,
    DesignNotDraftedError,
    DesignNotFoundError,
    KernelIntegrityError,
    SourceArtifactMissingError,
    StaleCompiledArtifactError,
    WorkspacePathError,
)
from rtb.flow.generation import (
    GenerationOutcomeKind,
    GenerationResult,
    _kernel_hashes,
    _verify_kernel_integrity,
)
from rtb.flow.minting import mint_generated_candidate
from rtb.flow.models import PositionSizingMode, StrategyDesign
from rtb.flow.semantics import (
    MINIMUM_VERIFIED_MATCHING_BARS,
    SemanticOutcome,
    evaluate_semantics,
    example_exit_evidence_counts,
    example_match_counts,
    reaches_the_evidence_floor,
    unobserved_declared_exit_ids,
    verified_example_match_counts,
)
from rtb.flow.staticcheck import run_static_checks
from rtb.flow.workspace_paths import (
    _check_no_symlink_ancestor,
    _is_symlink_or_junction,
    reject_symlinked_design_root,
)
from rtb.storage.campaigns import Campaign, CampaignRepository, ExecutionProfileRepository
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.storage.strategy_designs import StrategyDesignRecord, StrategyDesignRepository
from rtb.tester.attestation import instrument_mql_lifecycle, parse_mql_dependency_plan
from rtb.tester.errors import CompileError, CompileLaunchError

__all__ = [
    "VerificationDeps",
    "VerificationWorkspace",
    "build_authoring_input_map",
    "freeze_and_mint",
    "verify_compile",
    "verify_semantic",
    "verify_smoke",
    "verify_static",
]

# IDENTICAL shape to `rtb.flow.authoring._DESIGN_ID_PATTERN` -- a safe
# path segment (lowercase alnum/`_`/`-`, 3-64 chars, starting with an
# alnum). Duplicated here rather than imported, mirroring this
# codebase's established per-module local-pattern convention.
_DESIGN_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{2,63}$")

_KERNEL_VERSION_PATTERN = re.compile(r'#define\s+RTB_KERNEL_VERSION\s+"([^"]+)"')

# `.ex5` streamed-hash discipline (task 12.1) -- a thin, dedicated
# sibling of `rtb.campaign.manifest.hash_ea_source()`, mirroring (not
# calling) its stat-before-open + streamed 64 KiB chunk + cumulative-byte
# TOCTOU-guard discipline, with a bound sized for a compiled binary
# artifact rather than that function's source-text-file sizing.
_HASH_CHUNK_SIZE_BYTES = 64 * 1024
_MAX_EX5_SIZE_BYTES = 10 * 1024 * 1024

@dataclass(frozen=True, slots=True)
class VerificationWorkspace:
    """The pure-layer verify/mint context: a DB connection + the two
    filesystem roots every verify/mint function needs. No `mcp` import,
    no clock, no randomness (mirrors `rtb.flow.authoring.
    AuthoringWorkspace`)."""

    conn: sqlite3.Connection
    workspace_root: Path
    kernel_root: Path


@dataclass(frozen=True, slots=True)
class VerificationDeps:
    """The terminal-backed effects `verify_compile`/`verify_smoke`/
    `verify_semantic`/`freeze_and_mint` call -- INJECTED (fakes in tests;
    `rtb.flow.adapters.make_real_*` in the one gated e2e). The SAME three
    `Callable` fields `rtb.flow.deps.GenerationDeps` carries, minus
    `generate_mq5_fn` (no codegen in this slice's verify surface). No
    defaults -- a caller must always supply all three explicitly."""

    compile_fn: CompileProjectFn
    smoke_fn: VerificationSmokeBacktestFn
    diagnostic_backtest_fn: VerificationDiagnosticBacktestFn


def build_authoring_input_map(
    design: StrategyDesign, *, diagnostic: bool
) -> AuthoringInputMap:
    """Build the complete MT5 input map owned by a registered design.

    The map deliberately excludes terminal and account settings. Passing it on
    every authoring backtest prevents MT5 from reusing cached tester inputs.
    """
    inputs: AuthoringInputMap = {
        parameter.name: parameter.default for parameter in design.parameters
    }
    inputs["InpMaxPositions"] = design.execution.max_positions
    if design.risk.mode is PositionSizingMode.FIXED_CASH_RISK:
        inputs["InpRiskPerTrade"] = design.risk.risk_per_trade
        inputs["InpFixedLot"] = 0.0
    else:
        inputs["InpFixedLot"] = design.risk.fixed_lot
        inputs["InpRiskPerTrade"] = 0.0
    inputs["InpDiagnosticMode"] = diagnostic
    return inputs


def _ensure_mcp_generation_authority(
    workspace: VerificationWorkspace,
    deps: VerificationDeps,
    *,
    design_id: str,
    candidate_id: str,
    design: StrategyDesign,
    mq5_path: Path,
    ex5_path: Path,
    design_root: Path,
    now_utc: str,
) -> tuple[str, str]:
    """Bridge MCP-authored bytes into the audited generation-attempt lifecycle."""
    repository = GenerationAttemptRepository(workspace.conn)
    try:
        selected = repository.selected(candidate_id)
    except ValueError:
        selected = None
    if selected is not None:
        if repository.code_sha256(selected.attempt_id) != _hash_ex5(ex5_path):
            raise StaleCompiledArtifactError("selected generation authority disagrees with MCP EX5")
        plan = json.loads(selected.seed.plan_json if selected.seed else "{}")
        return selected.attempt_id, str(plan["authored_source"])

    latest = repository.latest(design_id)
    if latest is not None and latest.candidate_key == candidate_id and latest.state == "SUCCEEDED":
        if repository.code_sha256(latest.attempt_id) != _hash_ex5(ex5_path):
            raise StaleCompiledArtifactError(
                "successful MCP generation authority disagrees with EX5"
            )
        plan = json.loads(repository.seed(latest.attempt_id).plan_json)
        return latest.attempt_id, str(plan["authored_source"])
    if latest is not None and latest.state in {"ALLOCATED", "SEEDED"}:
        repository.finish_non_success(
            attempt_id=latest.attempt_id, state="ABORTED", recorded_at_utc=now_utc
        )

    authored_source = mq5_path.read_text(encoding="utf-8")
    kernel_hashes = _kernel_hashes(Path(workspace.kernel_root))
    generation_input = hashlib.sha256(
        json.dumps(
            {
                "candidate_id": candidate_id,
                "design": json.loads(design.model_dump_json()),
                "design_id": design_id,
                "kernel_hashes": dict(sorted(kernel_hashes.items())),
                "kernel_version": _read_kernel_version_from_workspace(design_root),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    attempt = repository.allocate(
        design_id=design_id,
        candidate_key=candidate_id,
        generation_input_sha256=generation_input,
        recorded_at_utc=now_utc,
    )
    probes, manifest = parse_mql_dependency_plan(authored_source)
    instrumented = instrument_mql_lifecycle(
        authored_source,
        generation_input_sha256=generation_input,
        inputs={
            parameter.name: {"integer": "int", "float": "double"}.get(
                parameter.type.value, parameter.type.value
            )
            for parameter in design.parameters
        },
        dependencies=probes,
    )
    seed = repository.append_seed(
        attempt_id=attempt.attempt_id,
        source_text=instrumented,
        plan_json=json.dumps(
            {
                "authored_source": authored_source,
                "authored_source_sha256": hashlib.sha256(authored_source.encode()).hexdigest(),
                "dependencies": manifest,
                "generation_input_sha256": generation_input,
            },
            sort_keys=True,
            separators=(",", ":"),
        ),
        recorded_at_utc=now_utc,
    )
    mq5_path.write_bytes(instrumented.encode("utf-8"))
    compiled = verify_compile(workspace, deps, design_id=design_id)
    if compiled.get("ok") is not True:
        repository.finish_non_success(
            attempt_id=attempt.attempt_id, state="FAILED", recorded_at_utc=now_utc
        )
        raise CompiledArtifactMissingError("instrumented MCP generation did not compile")
    ex5_sha256 = _hash_ex5(ex5_path)
    repository.append_code_authority(
        attempt_id=attempt.attempt_id,
        seed_sha256=seed.seed_sha256,
        ex5_sha256=ex5_sha256,
        recorded_at_utc=now_utc,
    )
    repository.finish_success(
        attempt_id=attempt.attempt_id, ex5_path=ex5_path, recorded_at_utc=now_utc
    )
    return attempt.attempt_id, authored_source


def _load_design(
    conn: sqlite3.Connection, design_id: str
) -> tuple[StrategyDesignRecord, StrategyDesign]:
    """Load `design_id`'s frozen `strategy_designs` row and reconstruct
    its `StrategyDesign` -- raises `DesignNotFoundError` when no row
    exists."""
    record = StrategyDesignRepository(conn).get(design_id)
    if record is None:
        raise DesignNotFoundError(
            f"no strategy_designs row exists for design_id {design_id!r} -- "
            "register_strategy_design must run first"
        )
    design = StrategyDesign.model_validate_json(record.design_json)
    return record, design


def _resolve_design_root(workspace_root: str | Path, design_id: str) -> Path:
    """Shared slug + realpath-containment check, IDENTICAL discipline to
    `rtb.flow.authoring._check_design_id_slug_and_containment` -- returns
    the resolved `design_root`; raises `WorkspacePathError` on an unsafe
    `design_id` or a `design_root` that would resolve outside
    `workspace_root`."""
    if not _DESIGN_ID_PATTERN.fullmatch(design_id):
        raise WorkspacePathError(
            f"design_id {design_id!r} is not a safe path segment -- must match "
            f"{_DESIGN_ID_PATTERN.pattern!r}"
        )
    workspace_root_path = Path(workspace_root)
    design_root = reject_symlinked_design_root(
        workspace_root_path, design_id, error_type=WorkspacePathError
    )
    resolved_workspace_root = Path(os.path.realpath(str(workspace_root_path)))
    resolved_design_root = Path(os.path.realpath(str(design_root)))
    if not resolved_design_root.is_relative_to(resolved_workspace_root):
        raise WorkspacePathError(
            f"design workspace {resolved_design_root} would resolve outside workspace_root "
            f"{resolved_workspace_root}; refusing"
        )
    return resolved_design_root


def _resolve_artifact_paths(
    workspace_root: str | Path, design_id: str, strategy_id: str
) -> tuple[Path, Path, Path]:
    """`(mq5_path, ex5_path, design_root)` under `design_root/Experts/
    <strategy_id>.{mq5,ex5}`, `design_root` resolved + realpath-contained
    via `_resolve_design_root()`. Reused unchanged by every verify
    function and by `freeze_and_mint` -- `design_root` is returned as a
    first-class value (mirroring `rtb.flow.authoring.
    _check_design_id_slug_and_containment`) so every call site uses it
    directly instead of re-deriving it lexically via `mq5_path.parent.
    parent`."""
    design_root = _resolve_design_root(workspace_root, design_id)
    mq5_path = design_root / "Experts" / f"{strategy_id}.mq5"
    ex5_path = mq5_path.with_suffix(".ex5")
    return mq5_path, ex5_path, design_root


_RECEIPT_FIELDS = frozenset(
    {"design_id", "ex5_sha256", "schema_version", "source_sha256", "strategy_id"}
)


def _receipt_path(design_root: Path) -> Path:
    return design_root / ".rtb-verification" / "compile-receipt.json"


def _stale_receipt(message: str) -> StaleCompiledArtifactError:
    return StaleCompiledArtifactError(
        f"{message} -- run compile_project again before freeze_and_mint"
    )


def _write_compile_receipt(
    design_root: Path, design_id: str, strategy_id: str, source_sha256: str, ex5_sha256: str
) -> None:
    receipt = _receipt_path(design_root)
    payload = json.dumps(
        {
            "design_id": design_id,
            "ex5_sha256": ex5_sha256,
            "schema_version": 1,
            "source_sha256": source_sha256,
            "strategy_id": strategy_id,
        },
        sort_keys=True,
        separators=(",", ":"),
    ) + chr(10)
    receipt_directory_fd = _open_receipt_directory(receipt.parent)
    temporary_name = f".{receipt.name}.{uuid.uuid4().hex}.tmp"
    if receipt_directory_fd is None:
        _write_compile_receipt_without_dir_fd(receipt, temporary_name, payload)
        return
    try:
        temporary_fd = os.open(
            temporary_name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
            dir_fd=receipt_directory_fd,
        )
        with os.fdopen(temporary_fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(
            temporary_name,
            receipt.name,
            src_dir_fd=receipt_directory_fd,
            dst_dir_fd=receipt_directory_fd,
        )
    finally:
        try:
            os.unlink(temporary_name, dir_fd=receipt_directory_fd)
        except FileNotFoundError:
            pass
        finally:
            os.close(receipt_directory_fd)


def _write_compile_receipt_without_dir_fd(receipt: Path, temporary_name: str, payload: str) -> None:
    """Windows fallback when CPython lacks descriptor-relative filesystem APIs.

    CPython on Windows does not expose ``dir_fd`` or ``O_NOFOLLOW``. Recheck
    the directory identity before each pathname operation so a detected swap
    fails before receipt publication; POSIX uses the stronger descriptor path.
    """
    receipt_directory = receipt.parent
    identity = _receipt_directory_identity(receipt_directory)
    temporary = receipt_directory / temporary_name
    try:
        _assert_receipt_directory_identity(receipt_directory, identity)
        with open(temporary, "x", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        _assert_receipt_directory_identity(receipt_directory, identity)
        os.replace(temporary, receipt)
    finally:
        if _receipt_directory_identity(receipt_directory, allow_missing=True) == identity:
            temporary.unlink(missing_ok=True)


def _open_receipt_directory(receipt_directory: Path) -> int | None:
    """Open the receipt directory without following a swapped symlink.

    The descriptor is used for every child operation, so a concurrent
    replacement after the identity check cannot redirect the receipt write.
    On POSIX, the descriptor is also the publication authority. Windows lacks
    those CPython APIs and takes the checked fallback below.
    """
    supports_dir_fd = {
        os.open,
        os.stat,
        os.unlink,
        os.replace,
    }.issubset(os.supports_dir_fd) and hasattr(os, "O_NOFOLLOW")

    receipt_directory.mkdir(exist_ok=True)
    before_open = _receipt_directory_identity(receipt_directory)
    if not supports_dir_fd:
        return None

    directory_fd = os.open(receipt_directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        opened = os.fstat(directory_fd)
        if (opened.st_dev, opened.st_ino) != (before_open.st_dev, before_open.st_ino):
            raise OSError(f"receipt directory {receipt_directory} changed while being opened")
        return directory_fd
    except BaseException:
        os.close(directory_fd)
        raise


def _receipt_directory_identity(
    receipt_directory: Path, *, allow_missing: bool = False
) -> tuple[int, int] | None:
    """JD2-5 (MINOR, design-round4.md § JD2-5): this was the one leaf
    check R2-D's own sweep (design-round2.md § R2-D, "the ancestor walk
    and every leaf check") missed -- it tested `stat.S_ISLNK` directly
    instead of the shared `_is_symlink_or_junction()` helper every other
    leaf check in this module already uses, so a Windows junction sitting
    at the receipt directory itself was invisible to it exactly like the
    five other leaf checks were before R2-D (junctions need no elevated
    privilege on this project's actual deployment platform, and neither
    `Path.is_symlink()` nor `os.path.islink()`, nor a bare `stat.S_ISLNK`
    test on an `lstat()` result, can see one)."""
    try:
        directory_stat = os.lstat(receipt_directory)
    except FileNotFoundError:
        if allow_missing:
            return None
        raise OSError(f"receipt directory {receipt_directory} disappeared") from None
    if _is_symlink_or_junction(receipt_directory) or not stat.S_ISDIR(directory_stat.st_mode):
        raise OSError(f"receipt directory {receipt_directory} is not a regular directory")
    return directory_stat.st_dev, directory_stat.st_ino


def _assert_receipt_directory_identity(
    receipt_directory: Path, expected_identity: tuple[int, int] | None
) -> None:
    if _receipt_directory_identity(receipt_directory) != expected_identity:
        raise OSError(f"receipt directory {receipt_directory} changed during receipt publication")


def _read_compile_receipt(design_root: Path, design_id: str, strategy_id: str) -> dict[str, object]:
    try:
        value = json.loads(_receipt_path(design_root).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise _stale_receipt("trusted compile receipt is missing or malformed") from exc
    if (
        not isinstance(value, dict)
        or set(value) != _RECEIPT_FIELDS
        or value.get("schema_version") != 1
        or value.get("design_id") != design_id
        or value.get("strategy_id") != strategy_id
        or any(
            not isinstance(value.get(key), str) or re.fullmatch(r"[0-9a-f]{64}", value[key]) is None
            for key in ("source_sha256", "ex5_sha256")
        )
    ):
        raise _stale_receipt(
            "trusted compile receipt does not match the required schema or identity"
        )
    return value


def _require_fresh_receipt(
    design_root: Path, design_id: str, strategy_id: str, mq5_path: Path, ex5_path: Path
) -> None:
    """D3 (design.md § "close the channel: receipt-gate the verify
    tools", scope extension): `verify_smoke`/`verify_semantic` used to
    gate ONLY on the `.ex5` artifact's presence and symlink-ness, with no
    compile-receipt check at all -- unlike `freeze_and_mint`, which is
    already receipt-bound and therefore safe. C2's own fix (`rtb.flow.
    generation`) quarantines a ghost `.ex5` left behind by an aborted
    generation attempt, but that closes today's KNOWN exits; a `.ex5`
    with no receipt binding it to the `.mq5` sitting beside it is not
    verifiable evidence, whatever produced it -- receipt-gating closes
    the whole CLASS instead ("close the channel, not the spelling", the
    same lesson the `JOURNAL_WRITE_BYPASS` round already established).

    Reuses the SAME receipt-read + current-hash comparison `freeze_and_
    mint` already performs, deliberately not a second check shape --
    raises `StaleCompiledArtifactError` (via `_stale_receipt`) when the
    receipt is missing/malformed/mismatched, exactly like `freeze_and_
    mint`'s own guard."""
    receipt = _read_compile_receipt(design_root, design_id, strategy_id)
    current_source_sha256 = hash_ea_source(mq5_path)
    current_ex5_sha256 = _hash_ex5(ex5_path)
    if (
        receipt["source_sha256"] != current_source_sha256
        or receipt["ex5_sha256"] != current_ex5_sha256
    ):
        raise _stale_receipt(
            "trusted compile receipt does not match the current source and binary -- this "
            "compiled artifact was never bound to a receipted compile_project run, or the "
            "source/binary changed since"
        )


def read_workspace_kernel_version(design_root: Path) -> str:
    """Public alias of `_read_kernel_version_from_workspace`.

    Exposed for `rtb.flow.adapters`, which needs the version to PARSE a
    diagnostic log and makes no integrity claim on it. Deliberately an
    alias rather than a move: every caller inside this module reaches the
    private name through the integrity discipline the private
    docstring describes, and renaming it would make that reasoning
    harder to follow at those call sites.

    THE CALLER OUTSIDE THIS MODULE MAKES NO INTEGRITY CLAIM, and that is
    the whole reason it may use this. `_verify_kernel_integrity()` is
    what proves the workspace copy is the audited kernel, and the
    adapter does not run it. It only needs the version string to decide
    how to read a log: a workspace whose version disagrees with the log
    makes `parse_diagnostic_log()` refuse, and the report then declares
    the cross-check unavailable. A wrong version can therefore cost the
    cross-check; it cannot produce a wrong verdict.
    """
    return _read_kernel_version_from_workspace(design_root)


def _read_kernel_version_from_workspace(design_root: Path) -> str:
    """Read `RTB_KERNEL_VERSION` from the WORKSPACE'S OWN copied
    `Include/RTB/StrategyContext.mqh` -- what the compiled `.ex5` was
    actually built against -- not `kernel_root`'s source of truth (task
    8's resolved Open Question).

    Audit finding G3.1: this docstring used to claim "the kernel-hash
    re-verify each verify/mint function already runs guarantees the two
    agree" -- FALSE at the time it was written: only `verify_compile`
    and `freeze_and_mint` called `_verify_kernel_integrity`, so
    `verify_semantic` called THIS function and evaluated evidence from a
    kernel copy it never proved was the audited one. Inside THIS module
    it is called only from `verify_semantic` and `freeze_and_mint`
    (`verify_compile` never reads the kernel version at all); as of this
    fix BOTH of those callers call `_verify_kernel_integrity` immediately
    before calling this function (`verify_static`/`verify_smoke` also
    now call `_verify_kernel_integrity`, though neither of them calls
    this particular function). That is what now actually guarantees the
    version read here matches `kernel_root`'s source of truth; do not let
    this docstring drift out of sync with that fact again.

    ONE CALLER REACHES THIS WITHOUT THAT GUARANTEE, through the public
    `read_workspace_kernel_version()` alias above: `rtb.flow.adapters`,
    which needs the version only to PARSE a diagnostic log for the
    report. It is a deliberate exception rather than a hole in the
    discipline, and the alias exists so that it is visible as one --
    reread its docstring for why an unverified version there can cost
    the decision cross-check but cannot produce a wrong verdict. Every
    caller that turns this version into a VERDICT still verifies the
    kernel first."""
    context_path = design_root / "Include" / "RTB" / "StrategyContext.mqh"
    text = context_path.read_text(encoding="utf-8")
    match = _KERNEL_VERSION_PATTERN.search(text)
    if match is None:
        raise KernelIntegrityError(
            f"{context_path} does not declare RTB_KERNEL_VERSION -- cannot version this "
            "kernel copy."
        )
    return match.group(1)


def _hash_ex5(path: str | Path) -> str:
    """Read-only sha256 of the compiled `.ex5` at `path` -- stat-before-
    open, streamed 64 KiB chunks, size-bounded with a cumulative-byte
    TOCTOU guard (mirrors, does not call, `rtb.campaign.manifest.
    hash_ea_source()`'s own discipline; task 12.1). Never loads the whole
    binary into memory at once. The resulting digest is validated with
    `rtb.campaign.manifest.validate_code_sha256()`, reused directly."""
    ex5_path = Path(path)
    try:
        size = ex5_path.stat().st_size
    except OSError as exc:
        raise ValueError(f"compiled .ex5 at {ex5_path!r} could not be stat()'d: {exc}") from exc

    if size == 0:
        raise ValueError(f"compiled .ex5 at {ex5_path!r} is empty; refusing to hash an empty file")
    if size > _MAX_EX5_SIZE_BYTES:
        raise ValueError(
            f"compiled .ex5 at {ex5_path!r} is {size} bytes, exceeding the "
            f"{_MAX_EX5_SIZE_BYTES}-byte size bound for a genuine compiled artifact; refusing "
            "to read the whole file into memory"
        )

    digest = hashlib.sha256()
    total_read = 0
    try:
        with ex5_path.open("rb") as handle:
            while True:
                chunk = handle.read(_HASH_CHUNK_SIZE_BYTES)
                if not chunk:
                    break
                total_read += len(chunk)
                if total_read > _MAX_EX5_SIZE_BYTES:
                    raise ValueError(
                        f"compiled .ex5 at {ex5_path!r} grew past the {_MAX_EX5_SIZE_BYTES}-byte "
                        "size bound while being read (exceeded after stat()'s own pre-read "
                        "check); refusing to hash it"
                    )
                digest.update(chunk)
    except OSError as exc:
        raise ValueError(f"compiled .ex5 at {ex5_path!r} could not be read: {exc}") from exc

    # D1 (cross-agent Judgment Day round 1, tasks.md 3.2): every check
    # above validates what `stat()` reported BEFORE the read loop ever
    # ran -- `total_read`, the actual byte count this function just
    # hashed, was never itself checked against anything. A file
    # truncated to zero bytes between the `stat()` call above and the
    # `open()`/read loop (a TOCTOU window this function's own docstring
    # already accepts as a known residual for OTHER purposes) silently
    # produced `hashlib.sha256().hexdigest()` -- the well-defined digest
    # of EMPTY input -- with no signal that the hashed bytes disagreed
    # with what `stat()` promised. A file that GREW mid-read past what
    # `stat()` reported (but stayed under `_MAX_EX5_SIZE_BYTES`, so the
    # loop's own cumulative-byte guard never fires) hashed a byte count
    # `size` never predicted, with the same silence. Both are now
    # detected and refused: `total_read == 0` (the file was truncated to
    # nothing under this function, despite a non-zero `stat()` size
    # already checked above) and `total_read != size` (the file's
    # length changed under the hash, in either direction) both raise
    # `ValueError` rather than returning a digest that binds a
    # provenance hash to bytes the caller never actually observed being
    # read.
    if total_read == 0:
        raise ValueError(
            f"compiled .ex5 at {ex5_path!r} produced zero bytes when read, despite a non-zero "
            f"stat() size ({size}) already checked above -- the file changed under the hash; "
            "refusing to return the empty-input digest as if it corresponded to what was stat()'d"
        )
    if total_read != size:
        raise ValueError(
            f"compiled .ex5 at {ex5_path!r} read {total_read} byte(s) but stat() reported "
            f"{size} byte(s) -- the file changed under the hash; refusing to bind a provenance "
            "digest to a byte count that was never actually observed"
        )

    code_sha256 = digest.hexdigest()
    validate_code_sha256(code_sha256)
    return code_sha256


def verify_compile(
    workspace: VerificationWorkspace, deps: VerificationDeps, *, design_id: str
) -> dict[str, object]:
    """Compile the design's currently-authored source (terminal-backed,
    faked in default tests). Missing OR symlinked (refused, audit finding
    F7, Judgment Day round 2) authored `.mq5` -> `SourceArtifactMissingError`.
    Re-verifies the workspace's copied kernel-hash pins before compiling.
    On `CompileError` -> `{status:"ok_false",
    ok:false, diagnostics:[...]}` (findings as data). `CompileLaunchError`
    (an infrastructure fault, never a candidate defect) is RE-RAISED
    unchanged. On success -> `{status:"ok", ok:true, ex5_path:<path>,
    diagnostics:[]}` -- the `.ex5` now sits in the workspace for
    `verify_smoke`/`verify_semantic`/`freeze_and_mint`, alongside a
    compiled-source sha256 sidecar (fix round, WARNING 3) `freeze_and_
    mint()` uses to refuse minting a `.ex5` that no longer matches the
    currently-authored source."""
    _record, design = _load_design(workspace.conn, design_id)
    mq5_path, ex5_path, design_root = _resolve_artifact_paths(
        workspace.workspace_root, design_id, design.strategy_id
    )
    # Audit finding F7 (Judgment Day round 2): `is_file()` alone FOLLOWS a
    # symlink, so without the `is_symlink()` check the source hashed
    # below (and bound into the trusted compile receipt) could come from
    # outside the containment boundary this module's docstring claims to
    # enforce. `verify_static`/`freeze_and_mint` already refuse a
    # symlinked `.mq5` this same way (this function's own `.ex5` output
    # check just below already refused a symlinked `.ex5`); this closes
    # the one remaining bare `is_file()` on the `.mq5` INPUT side. R2-D
    # (WARNING, design-round2.md § R2-D): every LEAF check in this
    # module (this one included) now goes through `rtb.flow.
    # workspace_paths._is_symlink_or_junction()` rather than a bare
    # `is_symlink()` -- a Windows junction is blind to `is_symlink()`/
    # `os.path.islink()` and needs no elevated privilege to create on
    # this project's actual deployment platform.
    if _is_symlink_or_junction(mq5_path) or not mq5_path.is_file():
        raise SourceArtifactMissingError(
            f"authored source {mq5_path} does not exist, or is a symlink (refused), for "
            f"design_id {design_id!r} -- write_project_file must run first"
        )
    # D2 (cross-agent Judgment Day round 1, tasks.md 3.3): every
    # `is_symlink()` check in this module (including the one immediately
    # above) only ever inspects the LEAF path (`mq5_path`/`ex5_path`
    # itself) -- an intermediate directory component between `design_
    # root` and that leaf (here, `design_root / "Experts"`) being a
    # symlink was never checked at all, so a swapped `Experts/` directory
    # could redirect every read below to arbitrary content outside the
    # containment boundary this module's docstring claims to enforce,
    # with every leaf-only check still reading green (the leaf NAME it
    # resolves to is not itself a symlink). Reuses `rtb.flow.
    # workspace_paths._check_no_symlink_ancestor()` (D4: moved there from
    # `rtb.flow.authoring`, its original home, so `rtb.flow.generation`
    # can share the SAME implementation too) rather than a second
    # implementation (its `(target, *, base, error_type)` signature already
    # fits this exact need,
    # and it already raises the SAME `WorkspacePathError` this module's
    # own containment checks use elsewhere -- see this module's own
    # docstring, "WorkspacePathError ... covers that escape case here
    # too") -- walks every directory component from `design_root` down
    # to `mq5_path`'s own parent, refusing if any of them (including
    # `design_root` itself) is a symlink.
    _check_no_symlink_ancestor(mq5_path, base=design_root, error_type=WorkspacePathError)

    kernel_root_path = Path(workspace.kernel_root)
    kernel_hashes = _kernel_hashes(kernel_root_path)
    _verify_kernel_integrity(design_root, kernel_root_path, kernel_hashes)
    _receipt_path(design_root).unlink(missing_ok=True)

    # Hashed BEFORE the compiler runs, and re-hashed after, so the
    # receipt records the bytes that were actually COMPILED. Hashing
    # only afterwards recorded whatever happened to be on disk when the
    # compiler finished: a source edited mid-compile would produce a
    # receipt pairing the new digest with a binary built from the old
    # text, and `freeze_and_mint` -- which only checks receipt-matches-
    # current -- would accept that pairing as sound.
    pre_compile_source_sha256 = hash_ea_source(mq5_path)

    try:
        produced_ex5_path = deps.compile_fn(mq5_path)
    except CompileLaunchError:
        raise
    except CompileError as exc:
        return {"status": "ok_false", "ok": False, "ex5_path": None, "diagnostics": [str(exc)]}

    if (
        Path(produced_ex5_path) != ex5_path
        or _is_symlink_or_junction(ex5_path)
        or not ex5_path.is_file()
    ):
        raise CompiledArtifactMissingError(
            f"compiler did not produce expected regular artifact {ex5_path}"
        )
    # D2 -- see the `.mq5` ancestor check above for the full rationale;
    # `ex5_path` shares the SAME `design_root / "Experts"` parent, so the
    # identical ancestor-symlink vector applies to the just-compiled
    # output.
    _check_no_symlink_ancestor(ex5_path, base=design_root, error_type=WorkspacePathError)
    post_compile_source_sha256 = hash_ea_source(mq5_path)
    if post_compile_source_sha256 != pre_compile_source_sha256:
        raise StaleCompiledArtifactError(
            f"authored source {mq5_path} changed while it was being compiled "
            f"({pre_compile_source_sha256!r} -> {post_compile_source_sha256!r}); the produced "
            "artifact corresponds to neither state with certainty -- refusing to write a "
            "compile receipt. Run compile_project again."
        )
    _write_compile_receipt(
        design_root, design_id, design.strategy_id, pre_compile_source_sha256, _hash_ex5(ex5_path)
    )

    return {
        "status": "ok",
        "ok": True,
        "ex5_path": str(produced_ex5_path),
        "diagnostics": [],
    }


def verify_static(workspace: VerificationWorkspace, *, design_id: str) -> dict[str, object]:
    """Pure static analysis of the design's currently-authored source --
    no `VerificationDeps` effect. Re-verifies the workspace's copied
    kernel-hash pins (audit finding G3.1) before analysing the source --
    this function used to run over whatever `Include/RTB` copy happened
    to sit on disk, never proving it was the audited one. Also refuses a
    `.mq5` that is itself a symlink (audit finding G5.2): `is_file()`
    alone FOLLOWS a symlink, so without this the statically analysed
    text could come from outside the containment boundary this module's
    docstring claims to enforce (`verify_compile` already refuses a
    symlinked `.ex5` the same way). Runs the Slice-2 `rtb.flow.
    staticcheck.run_static_checks(source, design)` module function;
    returns the `StaticCheckReport` as data -- never raises for "the
    source failed", only for a missing design row/authored source, an
    unsafe symlinked source, or a kernel-integrity violation."""
    record, design = _load_design(workspace.conn, design_id)
    mq5_path, _ex5_path, design_root = _resolve_artifact_paths(
        workspace.workspace_root, design_id, design.strategy_id
    )
    if _is_symlink_or_junction(mq5_path) or not mq5_path.is_file():
        raise SourceArtifactMissingError(
            f"authored source {mq5_path} does not exist, or is a symlink (refused), for "
            f"design_id {design_id!r} -- write_project_file must run first"
        )
    # D2 -- see `verify_compile`'s identical check for the full
    # rationale.
    _check_no_symlink_ancestor(mq5_path, base=design_root, error_type=WorkspacePathError)

    kernel_root_path = Path(workspace.kernel_root)
    kernel_hashes = _kernel_hashes(kernel_root_path)
    _verify_kernel_integrity(design_root, kernel_root_path, kernel_hashes)

    source = mq5_path.read_text(encoding="utf-8")
    professional = (
        ExecutionProfileRepository(workspace.conn)
        .project_for_campaign(record.campaign_id)
        .profile_id
        is not None
    )
    report = run_static_checks(
        source, design, require_dependency_declarations=professional
    )
    return {
        "status": "ok",
        "passed": report.passed,
        "findings": [
            {
                "code": finding.code.value,
                "severity": finding.severity.value,
                "message": finding.message,
                "line": finding.line,
            }
            for finding in report.findings
        ],
    }


def verify_smoke(
    workspace: VerificationWorkspace, deps: VerificationDeps, *, design_id: str
) -> dict[str, object]:
    """Run one sanity smoke backtest over the design's compiled `.ex5`
    (terminal-backed, faked in default tests). Requires the `.ex5`
    present (`verify_compile` must have run) and refuses a symlinked
    `.ex5` (audit finding F7, Judgment Day round 2 -- `is_file()` alone
    FOLLOWS a symlink) -- either case -> `CompiledArtifactMissingError`.
    Re-verifies the workspace's copied kernel-hash pins before running
    the backtest (audit finding G3.1 -- previously only `verify_compile`/
    `freeze_and_mint` did). Returns `{passed, trades, messages}` as
    data."""
    _record, design = _load_design(workspace.conn, design_id)
    mq5_path, ex5_path, design_root = _resolve_artifact_paths(
        workspace.workspace_root, design_id, design.strategy_id
    )
    # Audit finding F7 (Judgment Day round 2): `is_file()` alone FOLLOWS a
    # symlink -- `verify_compile` already refuses a symlinked `.ex5`
    # output the same way; this closes the same gap on the `.ex5` INPUT
    # side here.
    if _is_symlink_or_junction(ex5_path) or not ex5_path.is_file():
        raise CompiledArtifactMissingError(
            f"compiled artifact {ex5_path} does not exist, or is a symlink (refused), for "
            f"design_id {design_id!r} -- compile_project must run first"
        )
    # D2 -- see `verify_compile`'s identical check for the full
    # rationale.
    _check_no_symlink_ancestor(ex5_path, base=design_root, error_type=WorkspacePathError)
    # D3 (design.md § "close the channel: receipt-gate the verify
    # tools") -- see `_require_fresh_receipt`'s own docstring.
    _require_fresh_receipt(design_root, design_id, design.strategy_id, mq5_path, ex5_path)

    kernel_root_path = Path(workspace.kernel_root)
    kernel_hashes = _kernel_hashes(kernel_root_path)
    _verify_kernel_integrity(design_root, kernel_root_path, kernel_hashes)

    report = deps.smoke_fn(ex5_path, build_authoring_input_map(design, diagnostic=False))
    return {
        "status": "ok",
        "passed": report.passed,
        "trades": report.trades,
        "messages": list(report.messages),
    }


def verify_semantic(
    workspace: VerificationWorkspace, deps: VerificationDeps, *, design_id: str
) -> dict[str, object]:
    """Run one diagnostic-mode backtest over the design's compiled `.ex5`
    and evaluate the SIGNAL_EVAL evidence against `design.
    acceptance_examples` (terminal-backed, faked in default tests).
    Requires the `.ex5` present and refuses a symlinked `.ex5` (audit
    finding F7, Judgment Day round 2 -- `is_file()` alone FOLLOWS a
    symlink) -- either case -> `CompiledArtifactMissingError`.
    Re-verifies the workspace's copied kernel-hash pins BEFORE reading
    `expected_kernel_version` (audit finding G3.1): this function used to
    read `RTB_KERNEL_VERSION` from the workspace's OWN copied `Include/
    RTB/StrategyContext.mqh` and evaluate SIGNAL_EVAL evidence against it
    WITHOUT ever proving that copy was the audited one -- only
    `verify_compile`/`freeze_and_mint` did that. `expected_kernel_version`
    is still read from the workspace's own copy (what the compiled `.ex5`
    was actually built against, not `kernel_root`'s source of truth), but
    only after `_verify_kernel_integrity` has confirmed that copy matches
    `kernel_root` byte-for-byte. A `DiagnosticParseError` (a candidate
    defect -- the generated code emitted malformed `Signal_Log` evidence)
    propagates unchanged; the MCP adapter maps it to a structured error
    result. Returns the `SemanticEvaluation` verdict as data."""
    _record, design = _load_design(workspace.conn, design_id)
    mq5_path, ex5_path, design_root = _resolve_artifact_paths(
        workspace.workspace_root, design_id, design.strategy_id
    )
    # Audit finding F7 (Judgment Day round 2): `is_file()` alone FOLLOWS a
    # symlink -- `verify_compile` already refuses a symlinked `.ex5`
    # output the same way; this closes the same gap on the `.ex5` INPUT
    # side here.
    if _is_symlink_or_junction(ex5_path) or not ex5_path.is_file():
        raise CompiledArtifactMissingError(
            f"compiled artifact {ex5_path} does not exist, or is a symlink (refused), for "
            f"design_id {design_id!r} -- compile_project must run first"
        )
    # D2 -- see `verify_compile`'s identical check for the full
    # rationale.
    _check_no_symlink_ancestor(ex5_path, base=design_root, error_type=WorkspacePathError)
    # D3 (design.md § "close the channel: receipt-gate the verify
    # tools") -- see `_require_fresh_receipt`'s own docstring.
    _require_fresh_receipt(design_root, design_id, design.strategy_id, mq5_path, ex5_path)

    kernel_root_path = Path(workspace.kernel_root)
    kernel_hashes = _kernel_hashes(kernel_root_path)
    _verify_kernel_integrity(design_root, kernel_root_path, kernel_hashes)

    expected_kernel_version = _read_kernel_version_from_workspace(design_root)

    raw_log = deps.diagnostic_backtest_fn(
        ex5_path, build_authoring_input_map(design, diagnostic=True)
    )
    records = parse_diagnostic_log(raw_log, expected_kernel_version=expected_kernel_version)
    signal_evals = extract_signal_evals(records)
    evaluation = evaluate_semantics(design, signal_evals)

    return {
        "status": "ok",
        "outcome": evaluation.outcome.value,
        "example_verdicts": {
            example_id: verdict.value for example_id, verdict in evaluation.example_verdicts.items()
        },
        "structural_violations": list(evaluation.structural_violations),
        "records_observed": evaluation.records_observed,
        # Change `rtb-flow-earned-ceiling-and-evidence-floor`, design.md §
        # "2.4 Payload" -- ADDITIVE: every example's matched-bar count, so
        # thin evidence is visible during ADVISORY triage, not only at
        # `freeze_and_mint`'s closing evidence floor. No existing key
        # above changes name, type or meaning.
        "example_match_counts": example_match_counts(evaluation),
        # Change `rtb-flow-exit-verification`, design § "Surface per-
        # example exit-evidence counts" -- ADDITIVE: per `expected_exit`
        # example, the count of DISTINCT exit-bearing matching bars.
        "example_exit_evidence_counts": example_exit_evidence_counts(evaluation),
    }


def freeze_and_mint(
    workspace: VerificationWorkspace,
    deps: VerificationDeps,
    *,
    design_id: str,
    campaign_id: str,
    candidate_id: str,
    now_utc: str,
    usage_fn: Callable[[Campaign, StrategyDesign, CampaignUsageInputs], CampaignUsage],
    generation: int | None = None,
    complexity_score: float | None = None,
) -> dict[str, object]:
    """THE closing gate -- re-validates the design's currently-authored
    source AUTHORITATIVELY (never trusting a prior `verify_static`/
    `verify_semantic` tool call), then mints via `rtb.flow.minting.
    mint_generated_candidate()` (the sole sanctioned candidate writer)
    inside that writer's own atomic transaction. Every fail branch below
    returns a structured `{"status":"rejected", ...}` result and mints
    NOTHING -- the design stays `DRAFTED`, re-authorable via
    `write_project_file`. Does NOT re-compile (the `.ex5`'s presence is
    the compile evidence) and does NOT gate on `verify_smoke` (smoke
    stays advisory triage; only static + semantic are authoritative).

    Raises `StaleCompiledArtifactError` (fix round, WARNING 3) if the
    pre-existing `.ex5`'s compiled-source sha256 sidecar is missing or no
    longer matches the CURRENT `.mq5` source's sha256 -- i.e. the source
    was edited since the last successful `compile_project` call, so the
    `.ex5` about to be minted would no longer correspond to the source
    just re-validated above; mints nothing. Raises `CampaignNotFoundError`
    (fix round, WARNING 2) if `campaign_id` names no `campaigns` row.

    The semantic stage rejects `SemanticOutcome.REFUTED`,
    `.INCONCLUSIVE`, AND `.NOT_APPLICABLE` (audit finding G2.3, added to
    the previous REFUTED/INCONCLUSIVE-only gate): a design whose
    acceptance examples are all prose-only never has any machine-
    checkable behavioral evidence for `verify_semantic` to have observed
    at all, and minting is the one place this module claims "verified"
    as fact rather than reports it as advisory triage -- `verify_semantic`
    itself, called on its own as an advisory tool, keeps reporting
    `NOT_APPLICABLE` honestly, unchanged.

    AFTER that outcome rejection, the semantic stage ALSO rejects a
    `VERIFIED` design whose evidence is a SINGLE matching bar (change
    `rtb-flow-earned-ceiling-and-evidence-floor`, design.md § "Decision 2
    (F2)"): minting requires at least one `VERIFIED` acceptance example
    resting on `MINIMUM_VERIFIED_MATCHING_BARS` (2) or more DISTINCT
    matching bars -- counted by `bar_time`, never by raw matched-record
    count, so a `TICK`-mode design's multiple `SIGNAL_EVAL` records on
    the SAME bar (`EvaluationTiming.TICK`'s anti-lookahead check is an
    explicit no-op, `semantics.py`'s `_check_anti_lookahead`) cannot
    clear the floor on repeated ticks of one bar alone (fix round 1,
    Judgment Day FIX 1) -- since one matching bar cannot distinguish the
    declared rule firing from a coincidence on that single bar. Loop-gate
    too, as of fix round 1 FIX 2 (`rtb.flow.generation`'s bounded-
    generation loop calls the SAME shared predicate,
    `rtb.flow.semantics.reaches_the_evidence_floor`) -- `evaluate_
    semantics()`'s verdict lattice and `verify_semantic()`'s own advisory
    `outcome` remain UNCHANGED by this rule.

    DISCLOSED RESIDUAL (bounded fix round, item 9, change
    `rtb-flow-exit-verification`): a design declaring an `expected_exit`
    acceptance example can still MINT with that exit expectation NEVER
    observed. `ExampleVerdict.EXIT_UNOBSERVED` behaves exactly like
    `NOT_OBSERVED` in `evaluate_semantics()`'s outcome aggregation (design
    § "Non-VERIFIED, non-REFUTED case"), so a design whose ONLY structured
    example is exit-only and stuck at `EXIT_UNOBSERVED` reads
    `INCONCLUSIVE` overall and is rejected here -- but a design carrying
    ANY OTHER `VERIFIED` example (entry/short evidence, say) that alone
    clears the floor still mints, even while every `expected_exit`
    example on the SAME design sits at `EXIT_UNOBSERVED` forever. This
    mirrors the pre-existing, already-accepted `NOT_OBSERVED` precedent
    exactly (a structured entry example that never matches does not block
    minting on a design with other VERIFIED evidence either) and matches
    this change's own spec -- it is INTENDED, not a gap this fix closes,
    but it was disclosed nowhere until now."""
    record = StrategyDesignRepository(workspace.conn).get(design_id)
    if record is None or record.status != "DRAFTED":
        raise DesignNotDraftedError(
            f"strategy_designs row for design_id {design_id!r} is not DRAFTED (row: "
            f"{record!r}); freeze_and_mint refuses to mint"
        )
    design = StrategyDesign.model_validate_json(record.design_json)

    mq5_path, ex5_path, design_root = _resolve_artifact_paths(
        workspace.workspace_root, design_id, design.strategy_id
    )
    # Audit finding G5.2: `is_file()` alone FOLLOWS a symlink, so without
    # this the receipt-bound source digest computed below, and the
    # authoritative static re-run's analysed text, could both come from
    # outside the containment boundary this module's docstring claims to
    # enforce (`verify_compile` already refuses a symlinked `.ex5` the
    # same way).
    if _is_symlink_or_junction(mq5_path) or not mq5_path.is_file():
        raise SourceArtifactMissingError(
            f"authored source {mq5_path} does not exist, or is a symlink (refused), for "
            f"design_id {design_id!r} -- write_project_file must run first"
        )
    # D2 -- see `verify_compile`'s identical check for the full
    # rationale. This is the MINT boundary -- the one place a digest
    # becomes a minted candidate's provenance -- so the ancestor check
    # applies here before either path is ever hashed.
    _check_no_symlink_ancestor(mq5_path, base=design_root, error_type=WorkspacePathError)
    # Audit finding G5.2/F7: the SAME symlink refusal the `.mq5` check
    # above and every other verify entry point applies. This is the mint
    # boundary -- the one place a digest becomes a minted candidate's
    # provenance -- so a symlinked `.ex5` pointing outside the workspace
    # must never reach `hash_ea_source`/the receipt comparison here.
    if _is_symlink_or_junction(ex5_path) or not ex5_path.is_file():
        raise CompiledArtifactMissingError(
            f"compiled artifact {ex5_path} does not exist, or is a symlink (refused), for "
            f"design_id {design_id!r} -- compile_project must run first"
        )
    _check_no_symlink_ancestor(ex5_path, base=design_root, error_type=WorkspacePathError)

    receipt = _read_compile_receipt(design_root, design_id, design.strategy_id)
    current_source_sha256 = hash_ea_source(mq5_path)
    current_ex5_sha256 = _hash_ex5(ex5_path)
    if (
        receipt["source_sha256"] != current_source_sha256
        or receipt["ex5_sha256"] != current_ex5_sha256
    ):
        raise _stale_receipt("trusted compile receipt no longer matches current source and binary")

    try:
        campaign = CampaignRepository(workspace.conn).get(campaign_id)
    except KeyError as exc:
        raise CampaignNotFoundError(
            f"no campaigns row exists for campaign_id {campaign_id!r}; freeze_and_mint refuses "
            "to mint"
        ) from exc
    authority_attempt_id: str | None = None
    authority_authored_source: str | None = None
    if ExecutionProfileRepository(workspace.conn).project_for_campaign(campaign.id).profile_id:
        authority_attempt_id, authority_authored_source = _ensure_mcp_generation_authority(
            workspace,
            deps,
            design_id=design_id,
            candidate_id=candidate_id,
            design=design,
            mq5_path=mq5_path,
            ex5_path=ex5_path,
            design_root=design_root,
            now_utc=now_utc,
        )
        receipt = _read_compile_receipt(design_root, design_id, design.strategy_id)
        current_source_sha256 = hash_ea_source(mq5_path)
        current_ex5_sha256 = _hash_ex5(ex5_path)
        if (
            receipt["source_sha256"] != current_source_sha256
            or receipt["ex5_sha256"] != current_ex5_sha256
        ):
            raise _stale_receipt("generation-authority compile receipt is not current")

    kernel_root_path = Path(workspace.kernel_root)
    kernel_hashes = _kernel_hashes(kernel_root_path)
    _verify_kernel_integrity(design_root, kernel_root_path, kernel_hashes)

    # Authoritative STATIC re-run -- re-reads the CURRENT authored
    # source, never trusts a prior `verify_static` tool call.
    #
    # Change `audit-queue-hardening`: the bytes ANALYSED are bound to the
    # bytes RECEIPTED. This used to be an independent second read, and
    # nothing compared it against the hash checked above or the digest
    # taken below. This module already treats concurrent artifact
    # replacement over this window as in scope -- its own comment says
    # the call "ran over a window long enough for the artifacts to have
    # been replaced underneath" -- but the mitigation it added protected
    # the DIGEST, not the analysed text.
    #
    # That gap mattered because this is the ONLY blocking static gate on
    # the mint path: `verify_static` is advisory by design and returns
    # findings as data, and `verify_compile` never runs the static
    # checks at all. So a `.mq5` swapped to a benign variant between the
    # receipt check and this read, then restored, yielded a matching
    # receipt, a matching final digest, a mint bound to the `.ex5` built
    # from the ORIGINAL -- and the only static analysis in the
    # authoritative path examining bytes that were neither hashed nor
    # compiled.
    #
    # Reading BYTES once and decoding from them, rather than re-reading,
    # is what closes it: there is no longer a second read to disagree
    # with the first.
    source_bytes = mq5_path.read_bytes()
    analysed_source_sha256 = hashlib.sha256(source_bytes).hexdigest()
    if analysed_source_sha256 != current_source_sha256:
        raise _stale_receipt(
            "the authored source changed between the receipt check and the static "
            f"analysis (receipted {current_source_sha256!r}, analysed "
            f"{analysed_source_sha256!r}) -- refusing to mint on analysis of bytes "
            "that are not the ones this receipt and binary attest to"
        )
    source = authority_authored_source or source_bytes.decode("utf-8")
    static_report = run_static_checks(
        source,
        design,
        require_dependency_declarations=authority_authored_source is not None,
    )
    if not static_report.passed:
        return {
            "status": "rejected",
            "stage": "static",
            "findings": [
                {
                    "code": finding.code.value,
                    "severity": finding.severity.value,
                    "message": finding.message,
                    "line": finding.line,
                }
                for finding in static_report.findings
            ],
        }

    # Authoritative SEMANTIC re-run -- a FRESH diagnostic-mode backtest,
    # never trusts a prior `verify_semantic` tool call.
    expected_kernel_version = _read_kernel_version_from_workspace(design_root)
    raw_log = deps.diagnostic_backtest_fn(
        ex5_path, build_authoring_input_map(design, diagnostic=True)
    )
    records = parse_diagnostic_log(raw_log, expected_kernel_version=expected_kernel_version)
    signal_evals = extract_signal_evals(records)
    evaluation = evaluate_semantics(design, signal_evals)
    # Audit finding G2.3: this gate used to reject only `REFUTED`/
    # `INCONCLUSIVE`, so a design whose acceptance examples were ALL
    # prose-only (zero `is_structured` examples -- see `semantics.py`'s
    # own verdict-lattice comment) minted with `NOT_APPLICABLE`, i.e.
    # with ZERO behavioral evidence that any observed bar ever agreed
    # with the design's claims. `verify_semantic`, the ADVISORY tool,
    # still reports `NOT_APPLICABLE` honestly -- unchanged, and the
    # lattice in `semantics.py` is unchanged -- this MINT GATE alone now
    # additionally refuses to mint on it, because minting is the one
    # place "verified" is claimed as fact rather than reported as
    # advisory triage.
    unobserved_exits = unobserved_declared_exit_ids(evaluation)
    if unobserved_exits:
        return {
            "status": "rejected",
            "stage": "semantic",
            "outcome": evaluation.outcome.value,
            "example_verdicts": {
                example_id: verdict.value
                for example_id, verdict in evaluation.example_verdicts.items()
            },
            "structural_violations": list(evaluation.structural_violations),
            "example_match_counts": example_match_counts(evaluation),
            "example_exit_evidence_counts": example_exit_evidence_counts(evaluation),
            "unobserved_exit_example_ids": list(unobserved_exits),
            "message": "every declared expected_exit claim must be observed before mint",
        }

    if evaluation.outcome in (
        SemanticOutcome.REFUTED,
        SemanticOutcome.INCONCLUSIVE,
        SemanticOutcome.NOT_APPLICABLE,
    ):
        result: dict[str, object] = {
            "status": "rejected",
            "stage": "semantic",
            "outcome": evaluation.outcome.value,
            "example_verdicts": {
                example_id: verdict.value
                for example_id, verdict in evaluation.example_verdicts.items()
            },
            "structural_violations": list(evaluation.structural_violations),
            # Change `rtb-flow-earned-ceiling-and-evidence-floor`, design.md
            # § "2.4 Payload" -- ADDITIVE, visible even on THIS rejection so
            # an operator can see the evidence shape without a second call.
            "example_match_counts": example_match_counts(evaluation),
            # Change `rtb-flow-exit-verification` -- ADDITIVE, same reason.
            "example_exit_evidence_counts": example_exit_evidence_counts(evaluation),
        }
        if evaluation.outcome is SemanticOutcome.NOT_APPLICABLE:
            result["message"] = (
                "minting requires at least one machine-checkable acceptance example "
                "(AcceptanceExample.conditions + expected_long_signal/expected_short_signal) "
                "that was actually OBSERVED to verify the design's behavior; every declared "
                "acceptance_example here is prose-only, so nothing was ever behaviorally "
                "checked against the diagnostic-mode backtest's evidence"
            )
        return result

    # Change `rtb-flow-earned-ceiling-and-evidence-floor`, design.md §
    # "Decision 2 (F2)", § "2.2 Placement -- mint gate only, lattice
    # untouched": runs AFTER the outcome rejection above, so a design
    # already rejected for `REFUTED`/`INCONCLUSIVE`/`NOT_APPLICABLE`
    # still reports THAT stage's own reason, never this one. Reaching
    # here means `evaluation.outcome is SemanticOutcome.VERIFIED` (the
    # only remaining lattice value) -- at least one example is `VERIFIED`,
    # but "at least one" says nothing about how many DISTINCT bars it
    # rests on (fix round 1, Judgment Day FIX 1 -- counted by `bar_time`,
    # never by raw matched-record count).
    if not reaches_the_evidence_floor(evaluation):
        return {
            "status": "rejected",
            "stage": "semantic",
            "outcome": evaluation.outcome.value,
            "example_verdicts": {
                example_id: verdict.value
                for example_id, verdict in evaluation.example_verdicts.items()
            },
            "structural_violations": list(evaluation.structural_violations),
            "message": (
                "minting requires at least one VERIFIED acceptance example resting on "
                f"{MINIMUM_VERIFIED_MATCHING_BARS} or more distinct matching bars -- one "
                "matching bar cannot distinguish the declared rule firing from a coincidence "
                "on a single bar (change `rtb-flow-earned-ceiling-and-evidence-floor`, "
                "design.md § \"Decision 2 (F2)\")"
            ),
            "verified_example_match_counts": verified_example_match_counts(evaluation),
            "example_match_counts": example_match_counts(evaluation),
            # Change `rtb-flow-exit-verification` -- ADDITIVE, same reason.
            "example_exit_evidence_counts": example_exit_evidence_counts(evaluation),
        }

    generation_result = GenerationResult(
        kind=GenerationOutcomeKind.GENERATED,
        project_dir=design_root,
        attempts=1,
        repairs={},
        ex5_path=ex5_path,
        failed_stage=None,
        feedback_history=(),
    )

    # WARNING 2 fix (fix round): `CampaignRepository.get()` raises a bare
    # `KeyError(campaign_id)` for an unknown campaign, which the MCP
    # adapter's `except KeyError` would otherwise mislabel "missing
    # required argument" even though `campaign_id` WAS supplied -- wrap
    # it into a typed `CampaignNotFoundError` so it maps correctly via
    # the adapter's `except FlowError` path instead.
    usage = usage_fn(
        campaign,
        design,
        CampaignUsageInputs(
            now_utc=now_utc,
            design_row_id=record.id,
            generation=generation,
            complexity_score=complexity_score,
        ),
    )

    # Final re-hash, with NOTHING between it and the mint. Everything
    # above -- the receipt match, the static re-run, a full diagnostic-
    # mode backtest, a campaign read, and `usage_fn`, which is an
    # arbitrary caller-supplied callback -- ran over a window long
    # enough for the artifacts to have been replaced underneath. The
    # digest computed here is bound to the candidate FOREVER as the
    # provenance of what was verified, so it is read at the last moment
    # it still can be: placing this any earlier leaves a residual window
    # in which a stale digest is persisted, which is the whole failure
    # mode being closed.
    final_source_sha256 = hash_ea_source(mq5_path)
    final_ex5_sha256 = _hash_ex5(ex5_path)
    if final_source_sha256 != current_source_sha256 or final_ex5_sha256 != current_ex5_sha256:
        raise _stale_receipt(
            "source and/or compiled binary changed while this design was being verified "
            f"(source {current_source_sha256!r} -> {final_source_sha256!r}, ex5 "
            f"{current_ex5_sha256!r} -> {final_ex5_sha256!r}); nothing minted"
        )

    code_sha256 = final_ex5_sha256

    candidate, _finalized_design = mint_generated_candidate(
        workspace.conn,
        campaign=campaign,
        design=design,
        design_id=design_id,
        candidate_id=candidate_id,
        generation=usage.generation,
        complexity_score=usage.complexity_score,
        code_sha256=code_sha256,
        usage=usage,
        now_utc=now_utc,
        generation_result=generation_result,
        reason="generation:minted",
    )
    if authority_attempt_id is not None:
        GenerationAttemptRepository(workspace.conn).select_success(
            candidate_key=candidate_id,
            attempt_id=authority_attempt_id,
            recorded_at_utc=now_utc,
        )

    return {
        "status": "minted",
        "design_id": design_id,
        "candidate_id": candidate.candidate_id,
        "code_sha256": code_sha256,
        "candidate_state": candidate.state,
        # Change `rtb-flow-earned-ceiling-and-evidence-floor`, design.md §
        # "2.4 Payload" -- ADDITIVE, same evaluation this mint already
        # cleared the evidence floor against.
        "example_match_counts": example_match_counts(evaluation),
        # Change `rtb-flow-exit-verification` -- ADDITIVE, same reason.
        "example_exit_evidence_counts": example_exit_evidence_counts(evaluation),
    }
