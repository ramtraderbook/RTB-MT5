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
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from rtb.campaign.limits import CampaignUsage, CampaignUsageInputs
from rtb.campaign.manifest import _MAX_EA_SOURCE_SIZE_BYTES, hash_ea_source, validate_code_sha256
from rtb.dependency_timeframes import has_relative_declarations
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
    VerificationError,
    WorkspacePathError,
)
from rtb.flow.generation import (
    GenerationOutcomeKind,
    GenerationResult,
    _kernel_hashes,
    _observer_input_kinds,
    _verify_kernel_integrity,
    observer_input_kinds,
)
from rtb.flow.limit_requirements import (
    TESTER_LIMIT_CAPABILITY,
    LimitSourceEvidence,
    bind_baked_limit_source,
    bind_limit_lifecycle,
    bind_limit_requirement,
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
from rtb.flow.staticcheck import _run_limit_verification_static_checks, run_static_checks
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
    "MintPublicationRequest",
    "MintSemanticObservation",
    "PublicationSink",
    "SmokeEvidenceClaim",
    "SmokeEvidenceClaimError",
    "SmokeEvidenceObservation",
    "SmokeEvidenceRequest",
    "SmokeEvidenceSink",
    "TARGET_MAGIC_INPUT_NAME",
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


@dataclass(frozen=True, slots=True)
class MintSemanticObservation:
    """The authoritative semantic re-run's OWN verdict, at the mint boundary.

    `cleared_evidence_floor` is carried explicitly because the mint gate applies
    a strictly stronger predicate than `evaluate_semantics()`'s outcome lattice
    (at least one VERIFIED example resting on two or more distinct bars). A
    projection that re-derived the floor would be reporting a verdict nobody
    took.
    """

    outcome: str
    records_observed: int
    cleared_evidence_floor: bool
    example_verdicts: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class MintPublicationRequest:
    """Everything a post-mint publication projection may learn from a mint.

    Deliberately small, and deliberately carries no path and no source bytes: a
    projection resolves the authority it needs from the native identities named
    here. The SEMANTIC verdict is present because it cannot be re-obtained
    without another terminal backtest; static evidence is absent because a pure
    static re-run over the retained source is reproducible at any time.
    """

    design_id: str
    campaign_id: str
    candidate_id: str
    now_utc: str
    semantic: MintSemanticObservation


class PublicationSink(Protocol):
    """The injected post-mint projection seam.

    A `Protocol` rather than an import of the library package, so the dependency
    points one way: `rtb.strategy_library` imports this module, `rtb.flow` never
    imports it. A sink returns the JSON-safe payload `freeze_and_mint()` embeds
    verbatim under `publication`.
    """

    def __call__(self, request: MintPublicationRequest) -> Mapping[str, object]:
        """Project one successful mint into the strategy library."""
        ...


@dataclass(frozen=True, slots=True)
class SmokeEvidenceObservation:
    """One native smoke run's ACTUAL observed result, with its exact subject.

    Built by `verify_smoke()` from the `SmokeReport` its OWN injected seam
    returned, plus the digests it took on both sides of that call. There is
    deliberately no caller-facing shape for this value: no MCP argument, no
    service parameter and no HTTP body carries one, so a declared verdict has
    no representation to travel through.

    WHAT IS NOT HERE. No path, no report text and no message from the seam.
    A message is produced by an injected callable -- it is not this codebase's
    text -- and an immutable evidence row is the worst place to discover that a
    third-party string contained a location. The verdict and the trade count
    ARE the observed result; the prose stays in the process that produced it.
    """

    passed: bool
    trades: int
    subject_source_sha256: str
    subject_ex5_sha256: str
    receipt_source_sha256: str
    receipt_ex5_sha256: str
    generation_attempt_id: str | None
    symbol: str
    timeframe: str
    kernel_version: str


@dataclass(frozen=True, slots=True)
class SmokeEvidenceClaim:
    """One smoke run's identity and exact subject, stated BEFORE it executes.

    This is the write-ahead half of the evidence seam, and it exists for a
    causality reason. A run whose result never reaches durable storage used to
    leave NO trace at all, so a later reader found the PREVIOUS reading still at
    the head of the history and presented it as the current one: a FAIL whose
    persistence failed was read as the older PASS, qualifying a version on a
    superseded measurement. Recording the claim before the run makes the gap
    visible and fail-closed -- the newest row for an artifact pair is then a
    claim with no result, which is not a qualification.

    It states NO verdict, because a run that has not returned has not failed.
    Like the observation, it carries no path and no message text.
    """

    subject_source_sha256: str
    subject_ex5_sha256: str
    receipt_source_sha256: str
    receipt_ex5_sha256: str
    generation_attempt_id: str | None
    symbol: str
    timeframe: str
    kernel_version: str


@dataclass(frozen=True, slots=True)
class SmokeEvidenceRequest:
    """Everything an evidence sink may learn from ONE PHASE of one smoke run.

    The native IDENTITY is carried as data rather than re-derived by the sink,
    because the run and the identity must describe the SAME moment: a sink that
    resolved the design again could file the observation against a row that had
    changed in between.

    `candidate_row_id` is absent on purpose. The qualifying smoke run happens
    BEFORE the mint (`run_smoke` is an authoring tool), so a candidate does not
    exist yet and naming one would mean inventing it. The link to a library
    version is made later, on the publication path, by matching the subject
    digests this request carries.

    `run_identity` is the ACTUAL EXECUTION's identity, and both phases of one
    run carry the SAME value. It is minted by `verify_smoke()` -- deliberately
    not derived from the artifacts, the result or the clock, and not accepted
    from any tool argument -- so two runs that share a subject, a verdict AND a
    timestamp are still two measurements that take two rows. `evidence` is the
    phase: a `SmokeEvidenceClaim` before the run, a `SmokeEvidenceObservation`
    with its result after it.
    """

    design_id: str
    campaign_id: str
    campaign_row_id: int
    strategy_id: str
    run_identity: str
    evidence: SmokeEvidenceClaim | SmokeEvidenceObservation


class SmokeEvidenceSink(Protocol):
    """The injected native-smoke evidence seam.

    A `Protocol` for the same one-way-dependency reason `PublicationSink` is
    one: `rtb.strategy_library` implements it, `rtb.flow` never imports it. A
    sink returns the JSON-safe payload `verify_smoke()` embeds verbatim under
    `smoke_evidence_claim` (the pre-run claim) or `smoke_evidence` (the
    observed result).

    A sink must already carry whatever clock it needs. This module owns no wall
    clock by contract, so the composition root closes over one -- and the same
    closure is what makes the OBSERVED moment the moment the run finished rather
    than the moment the caller started typing.
    """

    def __call__(self, request: SmokeEvidenceRequest) -> Mapping[str, object]:
        """Persist one phase of ONE observed smoke run and report the outcome."""
        ...


class SmokeEvidenceClaimError(VerificationError):
    """A smoke run was NOT dispatched because its pre-run claim is not durable.

    Raised by `verify_smoke()` when an `evidence_sink` is installed and the CLAIM
    phase could not be persisted, and raised BEFORE `deps.smoke_fn` is ever
    called. This is the one seam failure that may not be isolated.

    WHY THIS ONE AND NOT THE OBSERVATION. The claim is what keeps a lost result
    from being read as an older verdict: without it, a run whose result never
    reached storage left the PREVIOUS reading at the head of the durable history
    and a later reader presented a superseded PASS as the current one --
    qualifying a version on a measurement it had already replaced. A run that
    starts without its claim reproduces exactly that state, so the only way not
    to create it is not to run. The OBSERVATION is different: by the time it is
    projected the terminal backtest has already been spent and its verdict is
    real, so failing the call there could not un-take the measurement -- it would
    only replace a truthful reading with a failure nobody can act on.

    DEFINED HERE RATHER THAN IN `rtb.flow.errors` because the claim/observation
    split is this seam's own vocabulary and `errors.py` lies outside this
    change's edit surface. It subclasses `VerificationError`, so every existing
    `except FlowError` handler -- the MCP adapter included -- keeps mapping it to
    a structured error result with no widening.

    The message carries the sink's bounded error KIND and never a raw exception
    message: an application-supplied string could disclose a path or a token.
    """


def build_authoring_input_map(
    design: StrategyDesign, *, diagnostic: bool, magic_number: int | None = None
) -> AuthoringInputMap:
    """Build the complete MT5 input map owned by a registered design.

    The map deliberately excludes terminal and account settings. Passing it on
    every authoring backtest prevents MT5 from reusing cached tester inputs.

    `magic_number` is the TARGET-OWNED strategy magic (work unit T4b, part 2),
    resolved by the caller from the target's own native identity and NEVER from
    the retained source's compiled default. `None` -- the default -- leaves the
    map exactly what it was before this parameter existed, which is what an
    ordinary authored design gets: `InpMagicNumber` is the one input the design's
    own declaration cannot derive (it is allocated per target, at the native
    identity), so it is supplied rather than inferred, and a value that is not a
    positive integer is refused instead of being passed through.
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
    if magic_number is not None:
        inputs = with_target_owned_magic(inputs, magic_number)
    return inputs


TARGET_MAGIC_INPUT_NAME = "InpMagicNumber"
"""The kernel input that carries a design's own NATIVE strategy identity.

The ONE spelling of it in this module, so the map builder and the adapter seam
that injects it into an already-built map cannot drift apart.
"""


def _require_target_owned_magic(value: object) -> int:
    """A positive, real integer magic, or a refusal.

    `bool` is an `int` in Python and a zero or negative magic is the shape a
    defaulted or placeholder value takes, so either would otherwise enter a
    dispatch as a plausible-looking identity.
    """
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise VerificationError(
            f"the target-owned strategy magic {value!r} is not a positive integer; an "
            "authoring dispatch configures the native identity its own strategy row owns "
            "or no identity input at all"
        )
    return value


def with_target_owned_magic(
    inputs: AuthoringInputMap, magic_number: int
) -> AuthoringInputMap:
    """The same input map, with the TARGET-OWNED native identity added (T4b/2).

    `InpMagicNumber` is the ONE input a design's own declaration cannot derive:
    it is allocated per target, at the native `strategies` row a reuse
    provisions, and it must NOT be the retained source's own compiled default.
    It is supplied here rather than inferred, and a value that is not a positive
    integer is refused instead of being passed through.

    Applied to an already-built map as well as from
    `build_authoring_input_map()`, because the adapter seam that carries the
    identity receives the map the flow built -- see
    `rtb.mcp.verification._with_target_owned_magic()`.
    """
    magic = _require_target_owned_magic(magic_number)
    return {**inputs, TARGET_MAGIC_INPUT_NAME: magic}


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
    require_limit = _requires_limit_verification(design)
    repository = GenerationAttemptRepository(workspace.conn)
    try:
        selected = repository.selected(candidate_id)
    except ValueError:
        selected = None
    if selected is not None:
        if require_limit:
            authored, _, _ = _verify_baked_limit_generation(
                repository, design, design_id=design_id, candidate_id=candidate_id,
                attempt_id=selected.attempt_id, mq5_path=mq5_path, ex5_path=ex5_path,
                design_root=design_root,
            )
            return selected.attempt_id, authored
        if repository.code_sha256(selected.attempt_id) != _hash_ex5(ex5_path):
            raise StaleCompiledArtifactError("selected generation authority disagrees with MCP EX5")
        plan = json.loads(selected.seed.plan_json if selected.seed else "{}")
        return selected.attempt_id, str(plan["authored_source"])

    latest = repository.latest(design_id)
    if (
        latest is not None and latest.candidate_key == candidate_id and latest.state == "SUCCEEDED"
        and (not require_limit or not _authored_receipt_present(design_root))
    ):
        if require_limit:
            authored, _, _ = _verify_baked_limit_generation(
                repository, design, design_id=design_id, candidate_id=candidate_id,
                attempt_id=latest.attempt_id, mq5_path=mq5_path, ex5_path=ex5_path,
                design_root=design_root,
            )
            return latest.attempt_id, authored
        if repository.code_sha256(latest.attempt_id) != _hash_ex5(ex5_path):
            raise StaleCompiledArtifactError(
                "successful MCP generation authority disagrees with EX5"
            )
        plan = json.loads(repository.seed(latest.attempt_id).plan_json)
        return latest.attempt_id, str(plan["authored_source"])
    limit_raw: bytes | None = None
    limit_evidence: dict[str, object] = {}
    if require_limit:
        kernel_root = Path(workspace.kernel_root)
        _verify_kernel_integrity(design_root, kernel_root, _kernel_hashes(kernel_root))
        _adapter, receipt, limit_raw = _select_limit_adapter(
            design_root, design_id, design, mq5_path, ex5_path, deps.diagnostic_backtest_fn,
        )
        if not _run_limit_verification_static_checks(limit_raw, design).passed:
            raise VerificationError("LIMIT generation refused by the authored static checks")
        raw_text = limit_raw.decode("utf-8")
        authored_source = raw_text.replace("\r\n", "\n").replace("\r", "\n")
        limit_evidence = {"limit_authored_receipt": receipt, "limit_authored_raw": raw_text}
    else:
        authored_source = mq5_path.read_text(encoding="utf-8")
    relative_plan = None
    if has_relative_declarations(authored_source):
        # Refuse new relative contracts before aborting/allocating authority.
        relative_plan = parse_mql_dependency_plan(
            authored_source, run_timeframe=design.market.timeframe
        )
    if latest is not None and latest.state in {"ALLOCATED", "SEEDED"}:
        repository.finish_non_success(
            attempt_id=latest.attempt_id, state="ABORTED", recorded_at_utc=now_utc
        )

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
    probes, manifest = relative_plan or parse_mql_dependency_plan(
        authored_source, run_timeframe=design.market.timeframe
    )
    instrumented = instrument_mql_lifecycle(
        authored_source,
        generation_input_sha256=generation_input,
        inputs=(
            _observer_input_kinds(design, static_passed=True) if require_limit
            else observer_input_kinds(design, authored_source)
        ),
        dependencies=probes,
        **({"run_timeframe": design.market.timeframe} if relative_plan else {}),
    )
    instrumented_bytes = instrumented.encode("utf-8")
    if limit_raw is not None:
        bind_baked_limit_source(
            design, limit_raw, instrumented_bytes, generation_input_sha256=generation_input,
        )
        if mq5_path.read_bytes() != limit_raw:
            raise _stale_receipt("LIMIT authored source drifted before instrumentation")
    seed = repository.append_seed(
        attempt_id=attempt.attempt_id,
        source_text=instrumented,
        plan_json=json.dumps(
            {
                "authored_source": authored_source,
                "authored_source_sha256": hashlib.sha256(authored_source.encode()).hexdigest(),
                "dependencies": manifest,
                "generation_input_sha256": generation_input,
                **limit_evidence,
            },
            sort_keys=True,
            separators=(",", ":"),
        ),
        recorded_at_utc=now_utc,
    )
    if require_limit:
        _receipt_path(design_root).unlink(missing_ok=True)
    mq5_path.write_bytes(instrumented_bytes)
    if require_limit:
        # The baked bytes have no authored receipt. The selected attempt will
        # authenticate this distinct build through the immutable seed and code rows.
        if hash_ea_source(mq5_path) != seed.source_sha256:
            raise _stale_receipt("LIMIT baked source differs from the retained generation seed")
        try:
            _compile_checked_product(deps, mq5_path, ex5_path, design_root, seed.source_sha256)
        except CompileLaunchError:
            raise
        except CompileError as exc:
            repository.finish_non_success(
                attempt_id=attempt.attempt_id, state="FAILED", recorded_at_utc=now_utc,
            )
            raise CompiledArtifactMissingError(
                "instrumented LIMIT generation did not compile"
            ) from exc
    else:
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


_SAFE_ERROR_KIND = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
"""The bounded shape of the error kind a mint payload may report.

Not a style rule: `_project_publication()` catches an ARBITRARY exception from
an application-supplied sink, and an exception message can carry anything -- an
absolute path, an environment value, a token interpolated by whatever failed.
The exception's TYPE NAME is bounded by construction (a class name), and this
regex is what makes even that bounded: a dynamically created class could be
named after its own payload.
"""


def _bounded_error_kind(error_type: object) -> str:
    """A bounded, non-arbitrary error kind for a type an exception carried."""
    name = getattr(error_type, "__name__", "")
    if not isinstance(name, str) or _SAFE_ERROR_KIND.fullmatch(name) is None:
        return "PublicationProjectionError"
    return name


def _project_publication(
    sink: PublicationSink, request: MintPublicationRequest
) -> Mapping[str, object]:
    """Run the injected post-mint projection WITHOUT letting it fail the mint.

    The candidate row is already committed by the time this runs, so raising
    here could not undo anything -- it would only replace a truthful "a candidate
    was minted" with a failure the caller cannot act on, and hide the mint that
    actually happened. The projection's outcome is therefore RETURNED as data,
    next to the native result, and a retry calls the projection alone.

    `Exception` is caught, not `FlowError`: the sink is application-supplied, and
    no library failure may turn a successful mint into a reported failure.

    WHAT TRAVELS OUT IS THE ERROR'S KIND AND NOTHING ELSE, and that is a
    deliberate restriction rather than an oversight. This payload reaches an
    MCP tool result, so whatever it carries is handed to a client: an arbitrary
    exception message could disclose an absolute path, a credential an adapter
    embedded, or the content of a record the sink was reading. The KIND is
    enough to act on -- it names the failure class -- and the message stays in
    the process that produced it. The same rule applies to a non-mapping return,
    where only the returned type's own name is echoed.
    """
    try:
        payload = sink(request)
    except Exception as exc:  # noqa: BLE001 -- see the docstring: isolation is the contract
        return {
            "status": "failed",
            "error": _bounded_error_kind(type(exc)),
            "message": (
                "the post-mint publication projection failed; the native mint is unaffected "
                "and the projection can be retried without minting again"
            ),
        }
    if not isinstance(payload, Mapping):
        return {
            "status": "failed",
            "error": "PublicationPayloadError",
            "message": (
                "the publication sink returned "
                f"{_bounded_error_kind(type(payload))}, not a mapping payload"
            ),
        }
    return payload


def _project_smoke_evidence(
    sink: SmokeEvidenceSink, request: SmokeEvidenceRequest
) -> Mapping[str, object]:
    """Run one smoke-evidence phase as DATA, for the phase that may be isolated.

    THIS IS THE OBSERVATION PROJECTION. By the time it runs the smoke backtest has
    already happened and its verdict is already computed, so raising here could
    not un-take the measurement -- it would only replace a truthful "the smoke run
    returned this" with a failure the caller cannot act on. The seam's outcome is
    RETURNED as data beside the verdict and the next call retries the seam alone.

    IT DELIBERATELY NO LONGER COVERS THE PRE-RUN CLAIM, and that reversal is the
    T3.1 correction. Isolating the claim meant a run still executed without a
    durable claim, which reproduces exactly the state the claim exists to prevent:
    a result that never reaches storage leaves the PREVIOUS reading at the head of
    the history and a later reader presents a superseded PASS as the current one.
    `verify_smoke()` therefore routes the claim through
    `_require_persisted_smoke_claim()` and refuses to dispatch the run when the
    claim is not durable. The projection function itself is still the ONE place a
    sink is called, so both phases keep the same bounded-error discipline.

    `Exception` is caught, not `FlowError`: the sink is application-supplied, and
    no persistence failure may replace a truthful reading with a failure the
    caller cannot act on.

    WHAT TRAVELS OUT IS THE ERROR'S KIND AND NOTHING ELSE, for the same reason
    `_project_publication()` restricts it: this payload reaches an MCP tool
    result, so an arbitrary exception message could disclose a path or a token.
    """
    try:
        payload = sink(request)
    except Exception as exc:  # noqa: BLE001 -- see the docstring: isolation is the contract
        return {
            "status": "failed",
            "error": _bounded_error_kind(type(exc)),
            "message": (
                "the native smoke observation could not be recorded; the smoke run itself "
                "completed and its verdict is reported beside this outcome"
            ),
        }
    if not isinstance(payload, Mapping):
        return {
            "status": "failed",
            "error": "SmokeEvidencePayloadError",
            "message": (
                "the smoke evidence sink returned "
                f"{_bounded_error_kind(type(payload))}, not a mapping payload"
            ),
        }
    return payload


def _require_persisted_smoke_claim(
    payload: Mapping[str, object],
) -> dict[str, object]:
    """A durable claim outcome, or a REFUSAL that stops the run before it starts.

    "Durable" is the sink's own reported vocabulary: `status == "recorded"` is
    the contract's statement that the phase was persisted. A sink that raised, or
    that returned something which is not a mapping, produces `status == "failed"`
    from `_project_smoke_evidence`, and ANYTHING that is not `recorded` is
    treated as no claim -- deliberately, because "the store probably took it" is
    not a fact a fail-closed seam may assume.

    The refusal happens HERE, before `deps.smoke_fn` is reached, so a claim that
    could not be made durable costs no terminal backtest. Compare the observation
    phase, which is projected as data because the measurement behind it is
    already taken.

    The message carries the sink's bounded error KIND and never a raw exception
    message: this error reaches an MCP tool result, and an application-supplied
    string could disclose a path or a token.
    """
    if payload.get("status") != "recorded":
        kind = payload.get("error")
        raise SmokeEvidenceClaimError(
            "the native smoke run's pre-run claim could not be persisted "
            f"({kind if isinstance(kind, str) else 'unknown sink outcome'}), so this run was "
            "NOT dispatched: without a durable claim a result that never reaches storage "
            "would be read as the PREVIOUS verdict, silently qualifying a version on a "
            "measurement it had already replaced"
        )
    return dict(payload)


def _smoke_generation_attempt_id(
    workspace: VerificationWorkspace, *, design_id: str, ex5_sha256: str
) -> str | None:
    """The generation attempt whose recorded code authority is THIS `.ex5`.

    CONSERVATIVE BY CONSTRUCTION, and the reason is the ordering the feature
    depends on: the qualifying smoke run happens BEFORE the mint, so for a first
    authorship no attempt exists yet and this returns `None`. That `None` means
    "no generation lineage was recorded when the run happened", which the
    library treats as the ordinary pre-mint case -- never as a mismatch, and
    never as authority to borrow another chain's attempt.

    When an attempt DOES exist for this design, it is named only if its recorded
    code authority is the digest of the artifact being smoked. An attempt that
    authorized a DIFFERENT binary is not this run's lineage, so it is not
    reported; the `receipt`/provenance resolution refuses that disagreeing state
    on its own, and understating lineage is the safe direction here.
    """
    repository = GenerationAttemptRepository(workspace.conn)
    latest = repository.latest(design_id)
    if latest is None or latest.state != "SUCCEEDED":
        return None
    if repository.code_sha256(latest.attempt_id) != ex5_sha256:
        return None
    return latest.attempt_id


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
    design_root: Path, design_id: str, strategy_id: str, source_sha256: str, ex5_sha256: str,
    *, limit_source: LimitSourceEvidence | None = None,
) -> None:
    receipt = _receipt_path(design_root)
    document: dict[str, object] = {
        "design_id": design_id,
        "ex5_sha256": ex5_sha256,
        "schema_version": 1,
        "source_sha256": source_sha256,
        "strategy_id": strategy_id,
    }
    if limit_source is not None:
        if limit_source.source_sha256 != source_sha256:
            raise _stale_receipt("LIMIT source preflight does not match the compiled source")
        document.update(schema_version=2, limit_design_sha256=limit_source.design_sha256)
    payload = json.dumps(document, sort_keys=True, separators=(",", ":")) + chr(10)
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


def _read_compile_receipt(
    design_root: Path, design_id: str, strategy_id: str, *, require_limit: bool = False,
) -> dict[str, object]:
    try:
        value = json.loads(_receipt_path(design_root).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise _stale_receipt("trusted compile receipt is missing or malformed") from exc
    return _validate_compile_receipt(value, design_id, strategy_id, require_limit=require_limit)


def _validate_compile_receipt(
    value: object, design_id: str, strategy_id: str, *, require_limit: bool,
) -> dict[str, object]:
    version = value.get("schema_version") if isinstance(value, dict) else None
    extra = {"limit_design_sha256"} if require_limit else set()
    if (
        not isinstance(value, dict)
        or set(value) != _RECEIPT_FIELDS | extra
        or version != (2 if require_limit else 1)
        or (require_limit and type(version) is not int)
        or value.get("design_id") != design_id
        or value.get("strategy_id") != strategy_id
        or any(
            not isinstance(value.get(key), str) or re.fullmatch(r"[0-9a-f]{64}", value[key]) is None
            for key in ("source_sha256", "ex5_sha256", *extra)
        )
    ):
        raise _stale_receipt(
            "trusted compile receipt does not match the required schema or identity"
        )
    return value


def _authored_receipt_present(design_root: Path) -> bool:
    receipt = _receipt_path(design_root)
    return receipt.exists() or _is_symlink_or_junction(receipt)


def _verify_baked_limit_generation(
    repository: GenerationAttemptRepository, design: StrategyDesign, *,
    design_id: str, candidate_id: str, attempt_id: str, mq5_path: Path,
    ex5_path: Path, design_root: Path,
) -> tuple[str, str, str]:
    """Verify a completed program-owned bake, including its retained authored v2 proof."""
    try:
        attempt = repository.get(attempt_id)
        if (attempt is None or attempt.state != "SUCCEEDED" or attempt.design_id != design_id
                or attempt.candidate_key != candidate_id):
            raise ValueError("the successful bake does not bind the requested candidate")
        for path in (mq5_path, ex5_path):
            if _is_symlink_or_junction(path) or not path.is_file():
                raise ValueError("missing or aliased baked artifact")
            _check_no_symlink_ancestor(path, base=design_root, error_type=WorkspacePathError)
        seed = repository.seed(attempt_id)
        baked_bytes = seed.source_text.encode("utf-8")
        with mq5_path.open("rb") as source:
            if source.read(len(baked_bytes) + 1) != baked_bytes:
                raise ValueError("baked workspace source differs from the retained generation seed")
        ex5_sha256 = repository.code_sha256_for_seed(attempt_id)
        if _hash_ex5(ex5_path) != ex5_sha256:
            raise ValueError("baked workspace EX5 differs from the retained code authority")
        plan = json.loads(seed.plan_json)
        if not isinstance(plan, dict) or (
            plan.get("generation_input_sha256") != attempt.generation_input_sha256
            or not isinstance(raw := plan.get("limit_authored_raw"), str)
        ):
            raise ValueError("missing retained LIMIT authorship provenance")
        authored = raw.replace("\r\n", "\n").replace("\r", "\n")
        if (plan.get("authored_source") != authored
                or plan.get("authored_source_sha256")
                != hashlib.sha256(authored.encode("utf-8")).hexdigest()):
            raise ValueError("retained authored source differs from the observer input")
        receipt = _validate_compile_receipt(
            plan.get("limit_authored_receipt"), design_id, design.strategy_id, require_limit=True,
        )
        evidence = bind_baked_limit_source(
            design, raw.encode("utf-8"), baked_bytes,
            generation_input_sha256=attempt.generation_input_sha256,
        )
        if (evidence.source_sha256 != receipt["source_sha256"]
                or evidence.design_sha256 != receipt["limit_design_sha256"]):
            raise ValueError("retained authored v2 receipt disagrees with its source and design")
    except (TypeError, ValueError, OSError, StaleCompiledArtifactError) as exc:
        raise _stale_receipt(f"baked LIMIT generation cannot be verified: {exc}") from exc
    return authored, seed.source_sha256, ex5_sha256


def _require_native_limit_adapter(adapter: object):
    from rtb.flow.adapters import _LimitedAdapter

    if type(adapter) is not _LimitedAdapter:
        raise VerificationError("LIMIT verification receipt requires a native adapter")
    return adapter


def _verify_authored_limit_receipt(
    design_root: Path, design_id: str, design: StrategyDesign,
    mq5_path: Path, ex5_path: Path,
) -> tuple[dict[str, object], bytes, str]:
    """Authenticate an authored v2 receipt without selecting or arming a tester."""
    if _is_symlink_or_junction(mq5_path) or not mq5_path.is_file():
        raise _stale_receipt("LIMIT source is missing or aliased")
    if _is_symlink_or_junction(ex5_path) or not ex5_path.is_file():
        raise _stale_receipt("LIMIT binary is missing or aliased")
    _check_no_symlink_ancestor(mq5_path, base=design_root, error_type=WorkspacePathError)
    _check_no_symlink_ancestor(ex5_path, base=design_root, error_type=WorkspacePathError)
    receipt = _read_compile_receipt(design_root, design_id, design.strategy_id, require_limit=True)
    with mq5_path.open("rb") as source:
        raw = source.read(_MAX_EA_SOURCE_SIZE_BYTES + 1)
    if len(raw) > _MAX_EA_SOURCE_SIZE_BYTES:
        raise _stale_receipt("LIMIT source exceeds the compile byte bound")
    try:
        evidence = bind_limit_lifecycle(design, raw)
    except (TypeError, ValueError) as exc:
        raise _stale_receipt("LIMIT source lifecycle preflight failed") from exc
    compiled_sha256 = _hash_ex5(ex5_path)
    if (
        evidence.design_sha256 != receipt["limit_design_sha256"]
        or evidence.source_sha256 != receipt["source_sha256"]
        or hash_ea_source(mq5_path) != receipt["source_sha256"]
        or compiled_sha256 != receipt["ex5_sha256"]
    ):
        raise _stale_receipt("LIMIT receipt does not match the current design and artifacts")
    return receipt, raw, compiled_sha256


def _select_limit_adapter(
    design_root: Path, design_id: str, design: StrategyDesign,
    mq5_path: Path, ex5_path: Path, adapter: object,
):
    """Arm the authored adapter only after the v2 receipt and native custody agree."""
    from rtb.flow.errors import GenerationConfigError
    from rtb.tester.pending_registry import PendingRegistryRefusal

    native = _require_native_limit_adapter(adapter)
    receipt, raw, compiled_sha256 = _verify_authored_limit_receipt(
        design_root, design_id, design, mq5_path, ex5_path,
    )
    try:
        return native.with_limit_completion(compiled_sha256), receipt, raw
    except (GenerationConfigError, PendingRegistryRefusal) as exc:
        raise VerificationError(
            "LIMIT verification requires current captured pending custody"
        ) from exc


def _prepare_limit_verification(
    design_root: Path, design_id: str, design: StrategyDesign,
    mq5_path: Path, ex5_path: Path, adapter: object,
):
    selected, receipt, raw = _select_limit_adapter(
        design_root, design_id, design, mq5_path, ex5_path, adapter,
    )
    if not _run_limit_verification_static_checks(raw, design).passed:
        raise VerificationError("LIMIT verification refused by the authored static checks")
    return selected, receipt


def _minted_limit_pair(
    workspace: VerificationWorkspace, record: StrategyDesignRecord, design_id: str,
    design: StrategyDesign, mq5_path: Path, ex5_path: Path, design_root: Path,
) -> tuple[str, dict[str, object]]:
    """Authenticate a minted design's selected bake; its authored receipt no longer exists.

    The subject is the program-baked pair bound by the selected generation's seed and
    code authority and by the candidate's minted code digest -- never the authored v2
    receipt and never any pre-mint smoke of the authored binary.
    """
    row = workspace.conn.execute(
        "SELECT candidate_id FROM candidates WHERE id=?", (record.candidate_id,)
    ).fetchone()
    if row is None:
        raise _stale_receipt("minted LIMIT candidate is unavailable")
    repository = GenerationAttemptRepository(workspace.conn)
    try:
        selected = repository.selected(row[0])
    except ValueError as exc:
        raise _stale_receipt("minted LIMIT generation selection is ambiguous") from exc
    if selected is None:
        raise _stale_receipt("minted LIMIT design has no selected generation")
    authored, source_sha256, ex5_sha256 = _verify_baked_limit_generation(
        repository, design, design_id=design_id, candidate_id=row[0],
        attempt_id=selected.attempt_id, mq5_path=mq5_path, ex5_path=ex5_path,
        design_root=design_root,
    )
    if record.code_sha256 != ex5_sha256:
        raise _stale_receipt("minted LIMIT code digest differs from the selected generation")
    return authored, {"source_sha256": source_sha256, "ex5_sha256": ex5_sha256}


def _prepare_minted_limit_verification(
    workspace: VerificationWorkspace, record: StrategyDesignRecord, design_id: str,
    design: StrategyDesign, mq5_path: Path, ex5_path: Path, design_root: Path,
    adapter: object,
):
    from rtb.flow.errors import GenerationConfigError
    from rtb.tester.pending_registry import PendingRegistryRefusal

    native = _require_native_limit_adapter(adapter)
    authored, pair = _minted_limit_pair(
        workspace, record, design_id, design, mq5_path, ex5_path, design_root,
    )
    if not _run_limit_verification_static_checks(authored.encode("utf-8"), design).passed:
        raise VerificationError("LIMIT verification refused by the authored static checks")
    try:
        return native.with_limit_completion(str(pair["ex5_sha256"])), pair
    except (GenerationConfigError, PendingRegistryRefusal) as exc:
        raise VerificationError(
            "LIMIT verification requires current captured pending custody"
        ) from exc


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


def _requires_limit_verification(design: StrategyDesign) -> bool:
    return any(cap.name == TESTER_LIMIT_CAPABILITY for cap in design.required_capabilities)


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
    limit_source = None
    if any(cap.name == TESTER_LIMIT_CAPABILITY for cap in design.required_capabilities):
        with mq5_path.open("rb") as source:
            raw = source.read(_MAX_EA_SOURCE_SIZE_BYTES + 1)
        if len(raw) > _MAX_EA_SOURCE_SIZE_BYTES:
            raise VerificationError("LIMIT authored source exceeds the compile byte bound")
        try:
            limit_source = bind_limit_requirement(design, raw)
        except ValueError as exc:
            raise VerificationError(f"LIMIT compile preflight refused: {exc}") from exc
        if limit_source is None or limit_source.source_sha256 != pre_compile_source_sha256:
            raise _stale_receipt("LIMIT authored source changed during compile preflight")

    try:
        produced_ex5_path = _compile_checked_product(
            deps, mq5_path, ex5_path, design_root, pre_compile_source_sha256,
        )
    except CompileLaunchError:
        raise
    except CompileError as exc:
        return {"status": "ok_false", "ok": False, "ex5_path": None, "diagnostics": [str(exc)]}
    _write_compile_receipt(
        design_root, design_id, design.strategy_id, pre_compile_source_sha256, _hash_ex5(ex5_path),
        limit_source=limit_source,
    )
    return {
        "status": "ok",
        "ok": True,
        "ex5_path": str(produced_ex5_path),
        "diagnostics": [],
    }


def _compile_checked_product(
    deps: VerificationDeps, mq5_path: Path, ex5_path: Path, design_root: Path,
    pre_compile_source_sha256: str,
) -> Path:
    """Run the configured compiler and authenticate its product, without choosing a receipt."""
    produced_ex5_path = deps.compile_fn(mq5_path)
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
    return produced_ex5_path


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
    unsafe symlinked source, or a kernel-integrity violation. A declared
    tester LIMIT on a bound campaign instead requires captured custody and
    the exact authored v2 build before the specialized static report."""
    record, design = _load_design(workspace.conn, design_id)
    mq5_path, ex5_path, design_root = _resolve_artifact_paths(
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

    profiles = ExecutionProfileRepository(workspace.conn)
    profile_id = profiles.project_for_campaign(record.campaign_id).profile_id
    if profile_id is not None and _requires_limit_verification(design):
        from rtb.tester.pending_registry import PendingRegistryAuthority, PendingRegistryRefusal

        try:
            profile = profiles.runtime_projection(profile_id).runtime_profile
            if profile is None or profile.symbol != design.market.symbol:
                raise ValueError("LIMIT design lacks a matching professional profile")
            profile.require_professional_decisive()
            custody = PendingRegistryAuthority.from_profile(profile)
            if custody is None:
                raise ValueError("LIMIT verification requires captured pending custody")
            custody.recheck()
        except (ValueError, PendingRegistryRefusal) as exc:
            raise VerificationError(f"LIMIT static verification refused: {exc}") from exc
        _, raw, _ = _verify_authored_limit_receipt(
            design_root, design_id, design, mq5_path, ex5_path,
        )
        report = _run_limit_verification_static_checks(raw, design)
    else:
        report = run_static_checks(
            mq5_path.read_text(encoding="utf-8"), design,
            require_dependency_declarations=profile_id is not None,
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
    workspace: VerificationWorkspace,
    deps: VerificationDeps,
    *,
    design_id: str,
    evidence_sink: SmokeEvidenceSink | None = None,
    diagnostic: bool = False,
) -> dict[str, object]:
    """Run one sanity smoke backtest over the design's compiled `.ex5`
    (terminal-backed, faked in default tests). Requires the `.ex5`
    present (`verify_compile` must have run) and refuses a symlinked
    `.ex5` (audit finding F7, Judgment Day round 2 -- `is_file()` alone
    FOLLOWS a symlink) -- either case -> `CompiledArtifactMissingError`.
    Re-verifies the workspace's copied kernel-hash pins before running
    the backtest (audit finding G3.1 -- previously only `verify_compile`/
    `freeze_and_mint` did). Returns `{passed, trades, messages}` as
    data.

    `evidence_sink` (work unit T3.1) is the OPTIONAL native-evidence seam. It
    is injected rather than imported because `rtb.flow` must never import
    `rtb.strategy_library`: the `Protocol` above is the seam, and the library
    package implements it. `None` -- the default -- leaves the returned payload
    exactly what it was before the seam existed, so no existing caller changes
    behaviour by omission.

    THE SUBJECT IS CHECKED ON BOTH SIDES OF THE RUN, and a run that cannot be
    bound to ONE pair of artifacts is REFUSED (a `StaleCompiledArtifactError`)
    rather than reported. This is the whole soundness of the seam: the smoke
    seam is an injected callable that may take minutes, and the `.mq5`/`.ex5`
    under it can be replaced while it runs. A verdict that provably belongs to
    neither the before nor the after state is not evidence about anything, and
    persisting it would be worse than persisting nothing -- a later reader
    cannot tell a substituted artifact from a genuine one once the digests have
    been filed. So the failure mode is closed by the same discipline
    `freeze_and_mint()` already applies to its own window: hash, run, hash
    again, refuse on disagreement.

    The compile RECEIPT is re-checked after the run too, not only before it.
    `_require_fresh_receipt()` proves the receipt bound the artifacts the run
    STARTED with; the artifacts could have been replaced -- source and binary
    together, with a fresh receipt -- while the run was in flight, and the
    post-run check is what makes the observation a statement about the
    receipted pair rather than about whichever pair happened to be on disk at
    some point.

    THE SEAM IS TWO-PHASE, AND THE ORDER IS THE MECHANISM. With a sink
    installed, this function records a `SmokeEvidenceClaim` BEFORE the run and
    the `SmokeEvidenceObservation` after it, both carrying ONE run identity
    minted here (never accepted from a caller or a tool argument). The claim is
    what keeps a lost result from being silently replaced by an older verdict:
    without it, a run whose persistence failed left the PREVIOUS reading at the
    head of the durable history, and a later reader presented a superseded PASS
    as the current one. A refused run -- the subject changed underneath it --
    therefore leaves an unresolved claim rather than nothing, which is a
    truthful "a run happened here and its result is not durable" and can be
    settled by a later successful run over the same artifacts.

    THE TWO PHASES FAIL DIFFERENTLY, AND THAT ASYMMETRY IS DELIBERATE. A claim
    that cannot be made durable means the run MUST NOT START: dispatch without a
    durable claim reproduces the very state the claim exists to prevent, so this
    raises `SmokeEvidenceClaimError` and no backtest is spent. The OBSERVATION is
    projected as data instead and never fails the call: by then the measurement
    is already taken, and replacing a truthful verdict with a failure would
    destroy the only fact the run produced. An absent sink keeps the payload
    exactly as it was before the seam existed.
    """
    if type(diagnostic) is not bool:
        raise ValueError("diagnostic must be a boolean")
    record, design = _load_design(workspace.conn, design_id)
    require_limit = _requires_limit_verification(design)
    if require_limit:
        _require_native_limit_adapter(getattr(deps, "smoke_fn", None))
    # Resolved BEFORE the run when an evidence sink is present: a design whose
    # campaign row cannot be read must fail before a backtest is spent, not
    # after. `KeyError` is converted because the MCP adapter maps that type to
    # "missing required argument" -- a true statement about nothing the operator
    # could fix by passing another key.
    campaign_public_id: str | None = None
    if evidence_sink is not None:
        try:
            campaign_public_id = CampaignRepository(workspace.conn).get_by_row_id(
                record.campaign_id
            ).campaign_id
        except KeyError as exc:
            raise CampaignNotFoundError(
                f"design {design_id!r} names campaign row {record.campaign_id!r}, which has "
                "no campaigns row; a smoke observation cannot be filed against an "
                "authorship with no campaign"
            ) from exc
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
    if not require_limit:
        _require_fresh_receipt(design_root, design_id, design.strategy_id, mq5_path, ex5_path)

    kernel_root_path = Path(workspace.kernel_root)
    kernel_hashes = _kernel_hashes(kernel_root_path)
    _verify_kernel_integrity(design_root, kernel_root_path, kernel_hashes)

    smoke_fn = deps.smoke_fn
    minted_limit = require_limit and record.candidate_id is not None
    if minted_limit:
        smoke_fn, pre_receipt = _prepare_minted_limit_verification(
            workspace, record, design_id, design, mq5_path, ex5_path, design_root, smoke_fn,
        )
    elif require_limit:
        smoke_fn, pre_receipt = _prepare_limit_verification(
            design_root, design_id, design, mq5_path, ex5_path, smoke_fn,
        )
    else:
        pre_receipt = _read_compile_receipt(design_root, design_id, design.strategy_id)
    pre_source_sha256 = hash_ea_source(mq5_path)
    pre_ex5_sha256 = _hash_ex5(ex5_path)
    if (
        pre_receipt["source_sha256"] != pre_source_sha256
        or pre_receipt["ex5_sha256"] != pre_ex5_sha256
    ):
        raise _stale_receipt(
            "trusted compile receipt does not describe the artifacts this smoke run is "
            "about to observe"
        )
    attempt_id = _smoke_generation_attempt_id(
        workspace, design_id=design_id, ex5_sha256=pre_ex5_sha256
    )

    # The run's OWN identity, minted here and nowhere else: not derived from
    # the artifacts, the verdict or the clock, and -- deliberately -- not a
    # parameter of this function, so no client, tool argument or adapter can
    # choose it. Two runs that agree on every observable fact are still two
    # measurements, and only an identity minted per execution keeps them apart.
    run_identity = uuid.uuid4().hex
    subject_source_sha256 = pre_source_sha256
    subject_ex5_sha256 = pre_ex5_sha256
    receipt_source_sha256 = str(pre_receipt["source_sha256"])
    receipt_ex5_sha256 = str(pre_receipt["ex5_sha256"])
    kernel_version = _read_kernel_version_from_workspace(design_root)

    # The WRITE-AHEAD half of the seam, recorded BEFORE the run starts -- and the
    # one seam fault that STOPS the run. If the result never reaches durable
    # storage, this claim is what keeps the PREVIOUS reading from being presented
    # as the current one: the run's claim is then the newest durable fact about
    # these artifacts and no verdict, so the check reads unqualified rather than
    # passing on a superseded measurement. A claim that could NOT be stored stops
    # the run here, before `deps.smoke_fn` is reached: dispatching without a
    # durable claim would create exactly the unnameable state this ordering
    # exists to prevent, and it would spend a real backtest doing it.
    claim_payload: dict[str, object] | None = None
    if evidence_sink is not None and campaign_public_id is not None:
        claim_payload = _require_persisted_smoke_claim(
            _project_smoke_evidence(
                evidence_sink,
                SmokeEvidenceRequest(
                    design_id=design_id,
                    campaign_id=campaign_public_id,
                    campaign_row_id=record.campaign_id,
                    strategy_id=design.strategy_id,
                    run_identity=run_identity,
                    evidence=SmokeEvidenceClaim(
                        subject_source_sha256=subject_source_sha256,
                        subject_ex5_sha256=subject_ex5_sha256,
                        receipt_source_sha256=receipt_source_sha256,
                        receipt_ex5_sha256=receipt_ex5_sha256,
                        generation_attempt_id=attempt_id,
                        symbol=design.market.symbol,
                        timeframe=design.market.timeframe,
                        kernel_version=kernel_version,
                    ),
                ),
            )
        )

    report = smoke_fn(ex5_path, build_authoring_input_map(design, diagnostic=diagnostic))

    # The POST-run subject, and the point of the pair. A run whose artifacts
    # changed underneath it is evidence about neither state.
    post_source_sha256 = hash_ea_source(mq5_path)
    post_ex5_sha256 = _hash_ex5(ex5_path)
    if post_source_sha256 != pre_source_sha256 or post_ex5_sha256 != pre_ex5_sha256:
        raise _stale_receipt(
            "the authored source and/or compiled binary changed while this smoke run was "
            f"executing (source {pre_source_sha256!r} -> {post_source_sha256!r}, ex5 "
            f"{pre_ex5_sha256!r} -> {post_ex5_sha256!r}); the observed verdict belongs to "
            "neither state with certainty, so no evidence can be bound to it -- run "
            "run_smoke again"
        )
    if minted_limit:
        _, post_receipt = _minted_limit_pair(
            workspace, record, design_id, design, mq5_path, ex5_path, design_root,
        )
    else:
        post_receipt = _read_compile_receipt(
            design_root, design_id, design.strategy_id, require_limit=require_limit,
        )
    if (
        post_receipt["source_sha256"] != post_source_sha256
        or post_receipt["ex5_sha256"] != post_ex5_sha256
        or (require_limit and post_receipt != pre_receipt)
    ):
        raise _stale_receipt(
            "the trusted compile receipt no longer describes the artifacts this smoke run "
            "observed; refusing to report a verdict that cannot be bound to a receipted "
            "pair -- run compile_project and run_smoke again"
        )

    result: dict[str, object] = {
        "status": "ok",
        "passed": report.passed,
        "trades": report.trades,
        "messages": list(report.messages),
    }
    if diagnostic and report.diagnostics is not None:
        result["diagnostics"] = report.diagnostics
    if evidence_sink is not None and campaign_public_id is not None:
        # Both phases are reported BESIDE the verdict rather than instead of it,
        # with one asymmetry: the CLAIM already had to be durable for the run to
        # have started at all (`_require_persisted_smoke_claim`), while the
        # OBSERVATION is isolated here because the measurement behind it is
        # already taken. The claim key is present exactly when a claim was
        # attempted, so a caller can tell "this run has a durable pre-run claim"
        # from "the seam is not wired".
        result["smoke_evidence_claim"] = claim_payload
        result["smoke_evidence"] = dict(
            _project_smoke_evidence(
                evidence_sink,
                SmokeEvidenceRequest(
                    design_id=design_id,
                    campaign_id=campaign_public_id,
                    campaign_row_id=record.campaign_id,
                    strategy_id=design.strategy_id,
                    run_identity=run_identity,
                    evidence=SmokeEvidenceObservation(
                        passed=report.passed,
                        trades=report.trades,
                        subject_source_sha256=subject_source_sha256,
                        subject_ex5_sha256=subject_ex5_sha256,
                        receipt_source_sha256=receipt_source_sha256,
                        receipt_ex5_sha256=receipt_ex5_sha256,
                        generation_attempt_id=attempt_id,
                        symbol=design.market.symbol,
                        timeframe=design.market.timeframe,
                        kernel_version=kernel_version,
                    ),
                ),
            )
        )
    return result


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
    require_limit = _requires_limit_verification(design)
    if require_limit:
        _require_native_limit_adapter(getattr(deps, "diagnostic_backtest_fn", None))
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
    if not require_limit:
        _require_fresh_receipt(design_root, design_id, design.strategy_id, mq5_path, ex5_path)

    kernel_root_path = Path(workspace.kernel_root)
    kernel_hashes = _kernel_hashes(kernel_root_path)
    _verify_kernel_integrity(design_root, kernel_root_path, kernel_hashes)

    expected_kernel_version = _read_kernel_version_from_workspace(design_root)
    diagnostic_fn = deps.diagnostic_backtest_fn
    verified_receipt = None
    if require_limit:
        diagnostic_fn, verified_receipt = _prepare_limit_verification(
            design_root, design_id, design, mq5_path, ex5_path, diagnostic_fn,
        )
    raw_log = diagnostic_fn(ex5_path, build_authoring_input_map(design, diagnostic=True))
    if verified_receipt is not None and (
        _read_compile_receipt(design_root, design_id, design.strategy_id, require_limit=True)
        != verified_receipt
        or hash_ea_source(mq5_path) != verified_receipt["source_sha256"]
        or _hash_ex5(ex5_path) != verified_receipt["ex5_sha256"]
    ):
        raise _stale_receipt("LIMIT build changed during semantic verification")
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
    publication_sink: PublicationSink | None = None,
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

    REQUIRED EXIT PROOF (change `rtb-flow-exit-verification`, residual
    RETIRED by JD-002): EVERY declared `expected_exit` acceptance example
    must have its claim actually EXERCISED. This gate refuses earlier in
    this function through the shared predicate
    `rtb.flow.semantics.unobserved_declared_exit_ids()`, which reports both
    `ExampleVerdict.EXIT_UNOBSERVED` (matching bars existed but none carried
    the `exit` key) and `ExampleVerdict.NOT_OBSERVED` (NO bar matched that
    example at all). A declared claim no bar ever matched is INCOMPLETE
    PROOF: it cannot satisfy the required exit proof, and it is not a
    refutation -- `REFUTED` is a strategy refutation handled by the outcome
    rejection, never by this predicate.

    The evidence floor below is a SEPARATE condition and stays EXISTENTIAL:
    ONE `VERIFIED` example resting on two or more distinct matching bars
    clears it, and that example need not declare any exit claim at all.
    Exit proof is per-declared-claim, so a design carrying other `VERIFIED`
    evidence and one unexercised declared exit claim is still refused here
    regardless of the floor. `evaluate_semantics()`'s verdict lattice, its
    outcome aggregation and `verify_semantic()`'s advisory `outcome` remain
    UNCHANGED."""
    record = StrategyDesignRepository(workspace.conn).get(design_id)
    if record is None or record.status != "DRAFTED":
        raise DesignNotDraftedError(
            f"strategy_designs row for design_id {design_id!r} is not DRAFTED (row: "
            f"{record!r}); freeze_and_mint refuses to mint"
        )
    design = StrategyDesign.model_validate_json(record.design_json)
    require_limit = _requires_limit_verification(design)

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

    generation_repo = GenerationAttemptRepository(workspace.conn)
    latest = generation_repo.latest(design_id) if require_limit else None
    resume_baked = (
        latest is not None and latest.candidate_key == candidate_id and latest.state == "SUCCEEDED"
        and not _authored_receipt_present(design_root)
    )
    if resume_baked:
        _, current_source_sha256, current_ex5_sha256 = _verify_baked_limit_generation(
            generation_repo, design, design_id=design_id, candidate_id=candidate_id,
            attempt_id=latest.attempt_id, mq5_path=mq5_path, ex5_path=ex5_path,
            design_root=design_root,
        )
    else:
        receipt = _read_compile_receipt(
            design_root, design_id, design.strategy_id, require_limit=require_limit,
        )
        current_source_sha256 = hash_ea_source(mq5_path)
        current_ex5_sha256 = _hash_ex5(ex5_path)
        if (
            receipt["source_sha256"] != current_source_sha256
            or receipt["ex5_sha256"] != current_ex5_sha256
        ):
            raise _stale_receipt(
                "trusted compile receipt no longer matches current source and binary"
            )

    try:
        campaign = CampaignRepository(workspace.conn).get(campaign_id)
    except KeyError as exc:
        raise CampaignNotFoundError(
            f"no campaigns row exists for campaign_id {campaign_id!r}; freeze_and_mint refuses "
            "to mint"
        ) from exc
    authority_attempt_id: str | None = None
    authority_authored_source: str | None = None
    profile = ExecutionProfileRepository(workspace.conn).project_for_campaign(campaign.id)
    profile_id = profile.profile_id
    if require_limit:
        _require_native_limit_adapter(deps.diagnostic_backtest_fn)
        if not profile_id or record.campaign_id != campaign.id:
            raise VerificationError(
                "LIMIT mint requires the design's captured professional profile"
            )
    if profile_id:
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
        if require_limit:
            authority_authored_source, current_source_sha256, current_ex5_sha256 = (
                _verify_baked_limit_generation(
                    generation_repo, design, design_id=design_id, candidate_id=candidate_id,
                    attempt_id=authority_attempt_id, mq5_path=mq5_path, ex5_path=ex5_path,
                    design_root=design_root,
                )
            )
        else:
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
    static_report = (
        _run_limit_verification_static_checks(source.encode("utf-8"), design)
        if require_limit else run_static_checks(
            source, design, require_dependency_declarations=authority_authored_source is not None,
        )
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
    diagnostic_fn = deps.diagnostic_backtest_fn
    if require_limit:
        diagnostic_fn = _require_native_limit_adapter(diagnostic_fn).with_limit_completion(
            current_ex5_sha256,
        )
    raw_log = diagnostic_fn(ex5_path, build_authoring_input_map(design, diagnostic=True))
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

    payload: dict[str, object] = {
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
    # The optional post-mint projection runs LAST: after the mint's own
    # transaction committed and after the generation authority was
    # selected, so it resolves the SAME durable state a later retry will
    # resolve. It is failure-isolated -- `publication` reports its outcome
    # BESIDE the native result rather than replacing it -- and an absent
    # sink leaves this payload exactly what it was before the hook existed.
    #
    # `cleared_evidence_floor=True` is OBSERVED, not inferred: control only
    # reaches here after `reaches_the_evidence_floor()` passed above, so the
    # projection is told what this mint proved and never asked to guess it.
    if publication_sink is not None:
        payload["publication"] = dict(
            _project_publication(
                publication_sink,
                MintPublicationRequest(
                    design_id=design_id,
                    campaign_id=campaign_id,
                    candidate_id=candidate.candidate_id,
                    now_utc=now_utc,
                    semantic=MintSemanticObservation(
                        outcome=evaluation.outcome.value,
                        records_observed=evaluation.records_observed,
                        cleared_evidence_floor=True,
                        example_verdicts=tuple(
                            sorted(
                                (example_id, verdict.value)
                                for example_id, verdict in evaluation.example_verdicts.items()
                            )
                        ),
                    ),
                ),
            )
        )
    return payload
