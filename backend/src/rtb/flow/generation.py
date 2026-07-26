"""Open MQL5 generation scaffolding + bounded repair loop (change
`rtb-flow-generation-front`, Slice 2, design § "Technical Approach" /
"Loop State Machine").

`scaffold_project()` turns a validated `StrategyDesign` + caller-minted
`candidate_id` into a byte-deterministic, self-contained MQL5 project
under a gitignored workspace (design § "Workspace Layout") -- no wall
clock anywhere, so the identical `(design, candidate_id, kernel_root)`
always produces byte-identical `params.json`/`strategy_design.json`/
initial `manifest.json` content.

`run_generation_loop()` drives that scaffolded project through
structural -> compile -> static -> smoke -> semantic, per attempt,
through the injectable `rtb.flow.deps.GenerationDeps` seam -- every
external effect (codegen, MetaEditor compile, smoke backtest,
diagnostic-mode backtest) is a `Callable` field; default pytest injects
fakes; the real adapters (`rtb.flow.adapters`) are exercised only by
the one gated `@real_terminal` test. Loop exhaustion (any stage's
repair budget spent) is a RESULT (`GenerationResult(kind=
GENERATION_FAILED, ...)`), never an exception -- the scaffolded
workspace is kept for forensics on failure, but the returned
`GenerationResult` is the ONLY success signal a caller may trust
(design § "Loop State Machine").

The fifth stage, `GenerationStage.SEMANTIC` (change
`rtb-flow-generation-front`, Slice 3, design-slice3.md § "Loop wiring"),
runs LOG-REPLAY semantic verification over diagnostic-mode `Signal_Log`
evidence after SMOKE succeeds: `deps.diagnostic_backtest_fn(ex5_path)`
runs a SEPARATE backtest, `rtb.flow.diagnostics.parse_diagnostic_log()`/
`extract_signal_evals()` turn its raw text into typed
`SignalEvalRecord`s (a `DiagnosticParseError` here is caught INSIDE the
loop and consumes `limits.max_semantic_repairs`, exactly like a
`StaticFinding` -- see `rtb.flow.errors`'s own docstring for why), and
`rtb.flow.semantics.evaluate_semantics()` produces the verdict.
`REFUTED`/`INCONCLUSIVE`/`NOT_APPLICABLE` feed repair feedback (audit
finding F8, Judgment Day round 2: `NOT_APPLICABLE` used to proceed
straight to `GENERATED` here, disagreeing with `rtb.flow.verification.
freeze_and_mint`'s own refusal to mint `NOT_APPLICABLE` -- a design
could "succeed" generation and then be permanently unmintable, since
`acceptance_examples` is write-once after registration; the two gates
now agree, and exhaustion carries an actionable message naming what to
change); only `VERIFIED` proceeds to `GENERATED`, writing
`traceability.json` via `rtb.flow.traceability.build_traceability_entries()`/
`write_traceability()` using the SAME `static_report` already computed
earlier in that attempt's STATIC stage (no `run_static_checks()`
re-run). `project_dir/diagnostic_log.txt` is written on every attempt
that reaches parseable SEMANTIC evidence (success or repair) -- same
"workspace kept for forensics" discipline `manifest.json` already
establishes.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from rtb.flow.deps import GenerationDeps, GenerationLimits
from rtb.flow.diagnostics import extract_signal_evals, parse_diagnostic_log
from rtb.flow.errors import DiagnosticParseError, KernelIntegrityError, ProjectLayoutError
from rtb.flow.models import StrategyDesign
from rtb.flow.semantics import SemanticOutcome, evaluate_semantics
from rtb.flow.staticcheck import StaticSeverity, run_static_checks
from rtb.flow.traceability import build_traceability_entries, write_traceability
from rtb.flow.validator import RESERVED_INPUT_NAMES
from rtb.flow.workspace_paths import reject_symlinked_design_root
from rtb.tester.errors import CompileError, CompileLaunchError

__all__ = [
    "DEFAULT_KERNEL_ROOT",
    "DEFAULT_WORKSPACE_ROOT",
    "GenerationOutcomeKind",
    "GenerationResult",
    "GenerationStage",
    "StageFeedback",
    "run_generation_loop",
    "scaffold_project",
]

# The five audited kernel files every generated project #includes and
# hash-pins (design § "Workspace Layout"). Deliberately duplicated here
# rather than imported from `rtb.flow.staticcheck` (which keeps its own
# copy private) -- this codebase's own established convention
# (`backend/tests/test_flow_kernel_layout.py`'s `_EXPECTED_KERNEL_FILES`)
# is a small, stable, per-module local tuple, not a shared constant
# module.
_KERNEL_FILENAMES: tuple[str, ...] = (
    "StrategyContext.mqh",
    "PositionOwnership.mqh",
    "RiskSizing.mqh",
    "TradeManagement.mqh",
    "SignalLogger.mqh",
)

_KERNEL_VERSION_PATTERN = re.compile(r'#define\s+RTB_KERNEL_VERSION\s+"([^"]+)"')

# A safe path segment: lowercase alnum/`_`/`-`, matching `StrategyDesign.
# strategy_id`'s own slug discipline (`rtb.flow.models._STRATEGY_ID_
# PATTERN`) -- rejects `..`/`/`/`\` outright, so a malicious/malformed
# `candidate_id` can never walk the scaffolded project directory outside
# `workspace_root` (threat matrix § "Generated-file classification").
_CANDIDATE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{2,63}$")

# Production default workspace/kernel roots, computed relative to this
# module's own file location (never a caller-supplied cwd): `backend/`
# is `parents[3]` from `backend/src/rtb/flow/generation.py`. These are
# NOT wired as actual function defaults (`scaffold_project`/
# `run_generation_loop` keep `workspace_root`/`kernel_root` required
# keyword-only parameters, design § "Interfaces") -- they exist so a
# production caller/test can reference the intended, `.gitignore`-line-
# 51-covered location (`backend/var/`) without hand-computing it.
_BACKEND_DIR = Path(__file__).resolve().parents[3]
DEFAULT_WORKSPACE_ROOT = _BACKEND_DIR / "var" / "generation"
DEFAULT_KERNEL_ROOT = _BACKEND_DIR / "mql5" / "kernel"


class GenerationStage(StrEnum):
    """The five stages `run_generation_loop()` drives, in order (design
    § "Loop State Machine"; `SEMANTIC` added by Slice 3, design-
    slice3.md § "Loop wiring" -- `dict.fromkeys(GenerationStage, 0)` for
    `repairs` needs no other code change)."""

    STRUCTURAL = "structural"
    COMPILE = "compile"
    STATIC = "static"
    SMOKE = "smoke"
    SEMANTIC = "semantic"


@dataclass(frozen=True, slots=True)
class StageFeedback:
    """One stage's repair feedback -- threaded back into
    `deps.generate_mq5_fn(design, feedback)` on the NEXT attempt."""

    stage: GenerationStage
    attempt: int
    messages: tuple[str, ...]


class GenerationOutcomeKind(StrEnum):
    """The two terminal outcomes `run_generation_loop()` returns."""

    GENERATED = "GENERATED"
    GENERATION_FAILED = "GENERATION_FAILED"


@dataclass(frozen=True, slots=True)
class GenerationResult:
    """The result of one `run_generation_loop()` call -- the ONLY
    success signal a caller may trust; a scaffolded workspace kept on
    disk after a `GENERATION_FAILED` outcome is never itself consumable
    evidence of success (design § "Loop State Machine")."""

    kind: GenerationOutcomeKind
    project_dir: Path
    attempts: int
    repairs: Mapping[GenerationStage, int]
    ex5_path: Path | None
    failed_stage: GenerationStage | None
    feedback_history: tuple[StageFeedback, ...]


def _kernel_hashes(kernel_root: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for filename in _KERNEL_FILENAMES:
        path = kernel_root / filename
        if not path.is_file():
            raise KernelIntegrityError(
                f"kernel file {path} does not exist under kernel_root {kernel_root}"
            )
        hashes[filename] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def _read_kernel_version(kernel_root: Path) -> str:
    context_path = kernel_root / "StrategyContext.mqh"
    text = context_path.read_text(encoding="utf-8")
    match = _KERNEL_VERSION_PATTERN.search(text)
    if match is None:
        raise KernelIntegrityError(
            f"{context_path} does not declare RTB_KERNEL_VERSION -- cannot version this "
            "kernel copy."
        )
    return match.group(1)


def _verify_kernel_integrity(
    project_dir: Path, kernel_root: Path, expected_hashes: Mapping[str, str]
) -> None:
    """Read-only re-verification (no write) -- called on EVERY loop
    iteration (design § "Loop State Machine": "re-verify kernel
    hashes"), catching drift introduced mid-loop even without a fresh
    `scaffold_project()` call."""
    include_dir = project_dir / "Include" / "RTB"
    for filename, expected_hash in expected_hashes.items():
        copied_path = include_dir / filename
        if not copied_path.is_file():
            raise KernelIntegrityError(
                f"copied kernel file {copied_path} is missing from the scaffolded project"
            )
        actual_hash = hashlib.sha256(copied_path.read_bytes()).hexdigest()
        if actual_hash != expected_hash:
            raise KernelIntegrityError(
                f"copied kernel file {copied_path} sha256 {actual_hash!r} no longer matches "
                f"its kernel_root ({kernel_root}) source of truth ({expected_hash!r}). "
                "Either this workspace was scaffolded against an older kernel and the kernel "
                "has since been revised (the ordinary case after a kernel version bump -- "
                "register a fresh design_id to scaffold against the current kernel; this "
                "workspace cannot be refreshed in place), or the copy was tampered with. "
                "Both are refused identically: a candidate is only ever verified against the "
                "kernel it will actually run."
            )


def _copy_or_verify_kernel(
    include_dir: Path, kernel_root: Path, kernel_hashes: Mapping[str, str]
) -> None:
    """Idempotent kernel materialization for `scaffold_project()`: a
    kernel file not yet present in `include_dir` is copied fresh; one
    already present is HASH-VERIFIED against `kernel_hashes`, never
    silently overwritten -- the copy no longer matching its source means
    either the kernel was revised since this workspace was scaffolded
    (the ordinary case) or the copy was altered, and both MUST raise
    `KernelIntegrityError` rather than quietly re-copying over the
    evidence. Re-copying would destroy the only record of which kernel
    the existing artifacts were actually built against."""
    for filename, expected_hash in kernel_hashes.items():
        destination = include_dir / filename
        if destination.is_file():
            actual_hash = hashlib.sha256(destination.read_bytes()).hexdigest()
            if actual_hash != expected_hash:
                raise KernelIntegrityError(
                    f"copied kernel file {destination} sha256 {actual_hash!r} no longer "
                    f"matches its kernel_root ({kernel_root}) source of truth "
                    f"({expected_hash!r}). Either this workspace was scaffolded against an "
                    "older kernel and the kernel has since been revised (the ordinary case "
                    "after a kernel version bump -- register a fresh design_id to scaffold "
                    "against the current kernel; this workspace cannot be refreshed in "
                    "place), or the copy was altered. Both are refused identically: a "
                    "candidate is only ever verified against the kernel it will actually run."
                )
            continue
        destination.write_bytes((kernel_root / filename).read_bytes())


def _write_manifest(
    project_dir: Path,
    *,
    candidate_id: str,
    design: StrategyDesign,
    kernel_version: str,
    kernel_hashes: Mapping[str, str],
    status: str,
    attempts: int,
    ex5_sha256: str | None,
    failed_stage: GenerationStage | None = None,
    repairs: Mapping[GenerationStage, int] | None = None,
    feedback_history: tuple[StageFeedback, ...] = (),
) -> None:
    """Writes `project_dir/manifest.json`. On a `status="failed"` write,
    also carries STAGE EVIDENCE (design § "Loop State Machine" promise):
    `failed_stage`, the per-stage `repairs` count, and every stage's
    terminal feedback message -- so a forensic look at a failed
    workspace never has to re-derive what actually went wrong from the
    scaffolded `.mq5` alone."""
    manifest: dict[str, object] = {
        "candidate_id": candidate_id,
        "strategy_id": design.strategy_id,
        "kernel_version": kernel_version,
        "kernel_hashes": dict(sorted(kernel_hashes.items())),
        "status": status,
        "attempts": attempts,
        "ex5_sha256": ex5_sha256,
    }
    if failed_stage is not None:
        manifest["failed_stage"] = failed_stage.value
        manifest["repairs"] = (
            {stage.value: count for stage, count in repairs.items()} if repairs else {}
        )
        manifest["feedback"] = [
            {"stage": entry.stage.value, "attempt": entry.attempt, "messages": list(entry.messages)}
            for entry in feedback_history
        ]
    (project_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
    )


def scaffold_project(
    design: StrategyDesign,
    candidate_id: str,
    *,
    workspace_root: str | Path,
    kernel_root: str | Path,
) -> Path:
    """Scaffold (or re-scaffold, idempotently) `workspace_root/
    candidate_id/` with the kernel copied + hash-pinned, `params.json`/
    `strategy_design.json`/an initial `manifest.json` (`status=
    "scaffolded"`) written, and an empty `Experts/` directory ready for
    `run_generation_loop()` to write `Experts/<design.strategy_id>.mq5`
    into on each attempt. No wall clock, no randomness -- byte-identical
    for the same `(design, candidate_id, kernel_root)` (design §
    "Workspace Layout").

    Raises `ProjectLayoutError` if `candidate_id` is not a safe path
    segment, or if the resulting project directory would resolve
    outside `workspace_root` (threat matrix § "Generated-file
    classification" -- defense in depth on top of the `candidate_id`
    shape check). Raises `KernelIntegrityError` if a kernel file is
    missing from `kernel_root`, or if the just-copied file's hash
    somehow fails to verify."""
    if not _CANDIDATE_ID_PATTERN.fullmatch(candidate_id):
        raise ProjectLayoutError(
            f"candidate_id {candidate_id!r} is not a safe path segment -- must match "
            f"{_CANDIDATE_ID_PATTERN.pattern!r}; refusing to scaffold."
        )

    workspace_root_path = Path(workspace_root)
    project_dir = reject_symlinked_design_root(
        workspace_root_path, candidate_id, error_type=ProjectLayoutError
    )
    resolved_workspace_root = workspace_root_path.resolve()
    resolved_project_dir = project_dir.resolve()
    if not resolved_project_dir.is_relative_to(resolved_workspace_root):
        raise ProjectLayoutError(
            f"scaffolded project directory {resolved_project_dir} would resolve outside "
            f"workspace_root {resolved_workspace_root}; refusing to write."
        )

    kernel_root_path = Path(kernel_root)
    kernel_hashes = _kernel_hashes(kernel_root_path)
    kernel_version = _read_kernel_version(kernel_root_path)

    (project_dir / ".rtb-verification" / "compile-receipt.json").unlink(missing_ok=True)
    experts_dir = project_dir / "Experts"
    include_dir = project_dir / "Include" / "RTB"
    experts_dir.mkdir(parents=True, exist_ok=True)
    include_dir.mkdir(parents=True, exist_ok=True)

    # Clear any stale `.mq5`/`.ex5` left over from a PREVIOUS generation
    # attempt sequence for this exact `candidate_id` (task 9 remediation)
    # -- a fresh scaffold/re-scaffold must never let an old, possibly
    # successfully-compiled binary linger as if it belonged to the run
    # that is about to start.
    stale_mq5_path = experts_dir / f"{design.strategy_id}.mq5"
    stale_ex5_path = stale_mq5_path.with_suffix(".ex5")
    for stale_path in (stale_mq5_path, stale_ex5_path):
        if stale_path.is_file():
            stale_path.unlink()

    _copy_or_verify_kernel(include_dir, kernel_root_path, kernel_hashes)

    params = {parameter.name: parameter.default for parameter in design.parameters}
    (project_dir / "params.json").write_text(
        json.dumps(params, indent=2, sort_keys=True), encoding="utf-8"
    )
    (project_dir / "strategy_design.json").write_text(
        design.model_dump_json(indent=2), encoding="utf-8"
    )

    _write_manifest(
        project_dir,
        candidate_id=candidate_id,
        design=design,
        kernel_version=kernel_version,
        kernel_hashes=kernel_hashes,
        status="scaffolded",
        attempts=0,
        ex5_sha256=None,
    )

    return project_dir


def _structural_check(source: object, design: StrategyDesign) -> tuple[str, ...]:
    """The cheap STRUCTURAL gate (design § "Loop State Machine"): a
    non-`str`/empty `source` is refused outright; otherwise checks every
    kernel `#include` and every reserved `Inp*` input declaration is
    present. Deliberately lighter than `run_static_checks()` (the
    STATIC stage) -- this only ever runs BEFORE a single line is
    written to disk or handed to MetaEditor."""
    if not isinstance(source, str) or not source.strip():
        return ("generated source is not a non-empty string",)

    messages: list[str] = []
    for filename in _KERNEL_FILENAMES:
        if filename not in source:
            messages.append(f"missing kernel #include for {filename!r}")

    for reserved_name in sorted(RESERVED_INPUT_NAMES):
        if not re.search(rf"\binput\b[^;\n]*\b{re.escape(reserved_name)}\b", source):
            messages.append(f"missing reserved input declaration {reserved_name!r}")

    return tuple(messages)


def run_generation_loop(
    design: StrategyDesign,
    candidate_id: str,
    deps: GenerationDeps,
    limits: GenerationLimits,
    *,
    workspace_root: str | Path,
    kernel_root: str | Path,
) -> GenerationResult:
    """Drive one candidate's generated `.mq5` through structural ->
    compile -> static -> smoke, per attempt, up to `limits.
    max_code_attempts` total codegen invocations, with per-stage repair
    caps (design § "Loop State Machine"). `CompileLaunchError` (an
    ENVIRONMENT/infrastructure fault, `rtb.tester.compile.compile_ea`'s
    own taxonomy) is RE-RAISED UNCHANGED -- it consumes no repair
    budget and never becomes `GENERATION_FAILED`, exactly like
    `rtb.orchestrator.driver`'s own `CompileLaunchError` handling."""
    project_dir = scaffold_project(
        design, candidate_id, workspace_root=workspace_root, kernel_root=kernel_root
    )
    kernel_root_path = Path(kernel_root)
    kernel_hashes = _kernel_hashes(kernel_root_path)
    kernel_version = _read_kernel_version(kernel_root_path)
    mq5_path = project_dir / "Experts" / f"{design.strategy_id}.mq5"

    feedback: tuple[StageFeedback, ...] = ()
    attempt = 0
    repairs: dict[GenerationStage, int] = dict.fromkeys(GenerationStage, 0)
    feedback_history: list[StageFeedback] = []

    def _fail(failed_stage: GenerationStage) -> GenerationResult:
        # A failed workspace must never keep a working binary around
        # (task 9 remediation): an earlier attempt IN THIS SAME loop run
        # may have compiled successfully before a later stage (STATIC/
        # SMOKE) rejected it, or before a later attempt regressed back to
        # a STRUCTURAL/COMPILE failure -- unlink any `.ex5` still sitting
        # next to `mq5_path` before this failure is persisted.
        ex5_path = mq5_path.with_suffix(".ex5")
        if ex5_path.is_file():
            ex5_path.unlink()
        _write_manifest(
            project_dir,
            candidate_id=candidate_id,
            design=design,
            kernel_version=kernel_version,
            kernel_hashes=kernel_hashes,
            status="failed",
            attempts=attempt,
            ex5_sha256=None,
            failed_stage=failed_stage,
            repairs=repairs,
            feedback_history=tuple(feedback_history),
        )
        return GenerationResult(
            kind=GenerationOutcomeKind.GENERATION_FAILED,
            project_dir=project_dir,
            attempts=attempt,
            repairs=dict(repairs),
            ex5_path=None,
            failed_stage=failed_stage,
            feedback_history=tuple(feedback_history),
        )

    def _repair(stage: GenerationStage, messages: tuple[str, ...]) -> None:
        stage_feedback = StageFeedback(stage=stage, attempt=attempt, messages=messages)
        feedback_history.append(stage_feedback)
        nonlocal feedback
        feedback = (stage_feedback,)
        repairs[stage] += 1

    while attempt < limits.max_code_attempts:
        source = deps.generate_mq5_fn(design, feedback)
        attempt += 1

        structural_messages = _structural_check(source, design)
        if structural_messages:
            _repair(GenerationStage.STRUCTURAL, structural_messages)
            continue

        mq5_path.parent.mkdir(parents=True, exist_ok=True)
        mq5_path.write_text(source, encoding="utf-8")
        _verify_kernel_integrity(project_dir, kernel_root_path, kernel_hashes)

        try:
            ex5_path = deps.compile_fn(mq5_path)
        except CompileLaunchError:
            # Environment/infrastructure fault, never a candidate defect
            # (compile.py's own taxonomy) -- re-raised unchanged, no
            # budget consumed, never GENERATION_FAILED.
            raise
        except CompileError as exc:
            if repairs[GenerationStage.COMPILE] >= limits.max_compile_repairs:
                return _fail(GenerationStage.COMPILE)
            _repair(GenerationStage.COMPILE, (str(exc),))
            continue

        static_report = run_static_checks(source, design)
        if not static_report.passed:
            if repairs[GenerationStage.STATIC] >= limits.max_static_repairs:
                return _fail(GenerationStage.STATIC)
            # `line` is included so repair feedback can LOCATE the
            # defect. Some findings name the offending text in their
            # message (EXTRA_INCLUDE carries the include path,
            # MACRO_UNSAFE_REPLACEMENT the macro and its replacement),
            # but others are inherently positional -- LINE_CONTINUATION
            # says only that a backslash splice exists somewhere. Without
            # the line the generator must guess which line of a
            # several-hundred-line file to repair, and each wrong guess
            # burns a repair from `limits.max_static_repairs`. The
            # interactive `verify_static` tool has always reported
            # `line`; the automated path simply dropped it.
            fail_messages = tuple(
                f"{finding.code.value} (line {finding.line}): {finding.message}"
                for finding in static_report.findings
                if finding.severity is StaticSeverity.FAIL
            )
            _repair(GenerationStage.STATIC, fail_messages)
            continue

        smoke_report = deps.smoke_fn(ex5_path)
        if not smoke_report.passed:
            if repairs[GenerationStage.SMOKE] >= limits.max_smoke_repairs:
                return _fail(GenerationStage.SMOKE)
            _repair(GenerationStage.SMOKE, smoke_report.messages)
            continue

        # SEMANTIC (Slice 3, design-slice3.md § "Loop wiring"): a
        # SEPARATE backtest run from `smoke_fn`'s own -- see design-
        # slice3.md's "Architecture Decisions" for why `SmokeReport`'s
        # existing contract stays untouched.
        raw_log = deps.diagnostic_backtest_fn(ex5_path)
        try:
            diagnostic_records = parse_diagnostic_log(
                raw_log, expected_kernel_version=kernel_version
            )
            signal_evals = extract_signal_evals(diagnostic_records)
        except DiagnosticParseError as exc:
            # A parse failure is about content the CANDIDATE'S OWN
            # generated code emitted via Signal_Log -- a candidate
            # defect, never an infrastructure fault (see `rtb.flow.
            # errors.DiagnosticParseError`'s own docstring). Caught
            # INSIDE the loop, never propagated.
            if repairs[GenerationStage.SEMANTIC] >= limits.max_semantic_repairs:
                return _fail(GenerationStage.SEMANTIC)
            _repair(GenerationStage.SEMANTIC, (str(exc),))
            continue

        evaluation = evaluate_semantics(design, signal_evals)
        # Forensics discipline (design-slice3.md § "Loop wiring"):
        # written on EVERY attempt that reaches parseable SEMANTIC
        # evidence (success or repair) -- a failed candidate's last
        # diagnostic log is never silently discarded.
        (project_dir / "diagnostic_log.txt").write_text(raw_log, encoding="utf-8")

        # Audit finding F8 (Judgment Day round 2): `freeze_and_mint`
        # (`rtb.flow.verification`, audit finding G2.3) refuses to mint a
        # `SemanticOutcome.NOT_APPLICABLE` design -- zero structured
        # acceptance examples means zero behavioral evidence was ever
        # observed to support the design's claims. This gate used to
        # disagree: it let `NOT_APPLICABLE` proceed straight to
        # `GENERATED`, so a design could "succeed" generation and only
        # discover it was PERMANENTLY unmintable once `freeze_and_mint`
        # ran -- `acceptance_examples` is write-once after
        # `register_strategy_design` (migration 016), and
        # `write_project_file` only ever rewrites `.mq5` source, so there
        # was no repair path at all; the only recovery was abandoning the
        # `design_id`. `NOT_APPLICABLE` now feeds repair feedback exactly
        # like `REFUTED`/`INCONCLUSIVE`, so the two gates agree, and the
        # loop fails with an ACTIONABLE message (what to change) instead
        # of reporting false success. Regenerating `.mq5` source can
        # never turn `NOT_APPLICABLE` into anything else -- the outcome
        # is entirely a function of `design.acceptance_examples`, which
        # is invariant across attempts -- so this always exhausts
        # `limits.max_semantic_repairs` deterministically; it is still
        # routed through the SAME per-stage repair/exhaustion machinery
        # as every other SEMANTIC verdict rather than special-cased, so
        # the feedback trail (`feedback_history`, the failed manifest)
        # stays uniform. `verify_semantic`, the advisory tool, is
        # UNCHANGED and keeps reporting `NOT_APPLICABLE` honestly on its
        # own.
        if evaluation.outcome in (
            SemanticOutcome.REFUTED,
            SemanticOutcome.INCONCLUSIVE,
            SemanticOutcome.NOT_APPLICABLE,
        ):
            if repairs[GenerationStage.SEMANTIC] >= limits.max_semantic_repairs:
                return _fail(GenerationStage.SEMANTIC)
            if evaluation.outcome is SemanticOutcome.NOT_APPLICABLE:
                semantic_messages = (
                    "minting requires at least one machine-checkable acceptance example "
                    "(AcceptanceExample.conditions + expected_long_signal/"
                    "expected_short_signal) that is actually OBSERVED to verify the design's "
                    "behavior; every declared acceptance_example on this design is prose-only, "
                    "so nothing was ever behaviorally checked against the diagnostic-mode "
                    "backtest's evidence -- register a NEW design_id with at least one "
                    "structured acceptance example (F8: this loop gate now agrees with "
                    "freeze_and_mint's mint gate, which also refuses NOT_APPLICABLE)",
                )
            else:
                semantic_messages = evaluation.structural_violations + tuple(
                    f"{example_id}: {verdict.value}"
                    for example_id, verdict in evaluation.example_verdicts.items()
                )
            _repair(GenerationStage.SEMANTIC, semantic_messages)
            continue

        # evaluation.outcome is VERIFIED -- proceed to SUCCESS.
        # `static_report` (already computed above, this same attempt) is
        # threaded forward -- no `run_static_checks()` re-run.
        entries = build_traceability_entries(
            design, static_report=static_report, semantic_evaluation=evaluation
        )
        write_traceability(project_dir, entries)

        ex5_sha256 = hashlib.sha256(Path(ex5_path).read_bytes()).hexdigest()
        _write_manifest(
            project_dir,
            candidate_id=candidate_id,
            design=design,
            kernel_version=kernel_version,
            kernel_hashes=kernel_hashes,
            status="generated",
            attempts=attempt,
            ex5_sha256=ex5_sha256,
        )
        return GenerationResult(
            kind=GenerationOutcomeKind.GENERATED,
            project_dir=project_dir,
            attempts=attempt,
            repairs=dict(repairs),
            ex5_path=Path(ex5_path),
            failed_stage=None,
            feedback_history=tuple(feedback_history),
        )

    # `max_code_attempts` itself exhausted (task 8 remediation): the
    # ACTUAL last-failed stage is whatever `feedback_history[-1].stage`
    # says, NOT necessarily STRUCTURAL -- a candidate can keep failing
    # at COMPILE/STATIC/SMOKE without ever tripping THAT stage's own
    # per-stage repair cap if the global attempt budget runs out first.
    # Reaching this line guarantees at least one `_repair()` call
    # happened (an immediate first-attempt success returns GENERATED
    # above instead), so `feedback_history` is never empty here.
    return _fail(feedback_history[-1].stage)
