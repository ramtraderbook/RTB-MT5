"""Tests for `rtb.flow.deps`/`rtb.flow.generation`/`rtb.flow.adapters`
-- the Slice 2 open-generation scaffolding + bounded repair loop
(change `rtb-flow-generation-front`, Slice 2, Unit 2b, tasks 4.2-4.3,
5.1, 6.1-6.6).

Entirely against fakes injected through `GenerationDeps` -- no real
codegen, no real MetaEditor, no real backtest. The one adapter-staging
guard test (task 5.1) exercises `make_real_compile_fn()`'s own
fail-closed refusal WITHOUT ever calling `compile_ea()` (an
out-of-tree `staging_root` is refused before anything is staged)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

import rtb.flow.generation as generation_module
from rtb.flow.adapters import _safe_rmtree, make_real_compile_fn
from rtb.flow.deps import GenerationDeps, GenerationLimits, SmokeReport
from rtb.flow.errors import (
    GenerationConfigError,
    GenerationError,
    KernelIntegrityError,
    ProjectLayoutError,
    WorkspaceOwnershipError,
)
from rtb.flow.generation import (
    _CANDIDATE_ID_PATTERN as _CANDIDATE_ID_PATTERN_FOR_TEST,
)
from rtb.flow.generation import (
    DEFAULT_KERNEL_ROOT,
    DEFAULT_WORKSPACE_ROOT,
    GenerationOutcomeKind,
    GenerationStage,
    run_generation_loop,
    scaffold_project,
)
from rtb.flow.models import (
    AcceptanceExample,
    EvaluationTiming,
    ExecutionSettings,
    MarketSpec,
    ParameterDefinition,
    ParameterType,
    PositionSizing,
    PositionSizingMode,
    SignalSpec,
    StrategyDesign,
)
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode, TerminalConfig
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.tester.attestation import TickAttestationError, instrument_mql_lifecycle
from rtb.tester.errors import CompileError, CompileLaunchError
from rtb.tester.guard import approve
from tests.conftest import read_kernel_version
from tests.test_orchestrator_autonomous import _runtime_database

# A minimal SIGNAL_EVAL diagnostic log whose semantic evaluation is
# always NOT_APPLICABLE for `_design()`'s prose-only acceptance example
# (Slice 3, design-slice3.md § "Verdict lattice") -- zero structured
# examples means every example degrades to UNCHECKED, so
# `SemanticOutcome.NOT_APPLICABLE` is always the result. USE ONLY where a
# test never reaches the SEMANTIC stage (a STRUCTURAL/COMPILE/STATIC/
# SMOKE-stage failure returns before SEMANTIC ever runs): since audit
# finding F8 (Judgment Day round 2), `NOT_APPLICABLE` is now
# repair-worthy exactly like `REFUTED`/`INCONCLUSIVE` (it no longer lets
# an attempt reach `GENERATED`) -- a test proving a genuine SEMANTIC-stage
# success must use `_structured_design()` plus a diagnostic log that
# actually VERIFIES instead of this fixture.
_KERNEL_VERSION = read_kernel_version()

_DEFAULT_DIAGNOSTIC_LOG = (
    f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=none;"
    "own_count=0;max_positions=1;lot=0.00;end=1"
)


def _default_diagnostic_fn(ex5_path: Path) -> str:
    return _DEFAULT_DIAGNOSTIC_LOG


_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "mql5"
_KERNEL_ROOT = DEFAULT_KERNEL_ROOT


def _read_fixture(name: str) -> str:
    return (_FIXTURES_DIR / name).read_text(encoding="utf-8")


def _design() -> StrategyDesign:
    return StrategyDesign(
        schema_version=1,
        strategy_id="flow-slice2-fixture",
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Moving-average crossover fixture used only by generation-loop tests.",
        signals=SignalSpec(
            entry_description="Fast MA crosses above/below the prior bar's value.",
            exit_description="Kernel-managed; no explicit exit signal in this fixture.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=(),
        parameters=(
            ParameterDefinition(
                name="FastPeriod",
                type=ParameterType.INT,
                default=10,
                minimum=2,
                maximum=50,
                step=1,
                optimizable=True,
            ),
        ),
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-1", given="a fast MA crossover", expect="a market order"
            ),
        ),
    )


_GENEROUS_LIMITS = GenerationLimits(
    max_code_attempts=10,
    max_compile_repairs=5,
    max_static_repairs=5,
    max_smoke_repairs=5,
    max_semantic_repairs=5,
)


class _FakeGenerator:
    """Fakes `GenerationDeps.generate_mq5_fn`. `script` is consumed one
    entry per call, in order; once exhausted, the LAST entry repeats
    forever. Records every `feedback` tuple it was called with."""

    def __init__(self, script: list[str]) -> None:
        self._script = list(script)
        self.received_feedback: list[tuple] = []

    def __call__(self, design: StrategyDesign, feedback: tuple) -> str:
        self.received_feedback.append(feedback)
        call_number = len(self.received_feedback) - 1
        return self._script[min(call_number, len(self._script) - 1)]


class _FakeCompiler:
    """Fakes `GenerationDeps.compile_fn`. `script` entries are either a
    truthy marker (write a fake `.ex5` next to `mq5_path` and return it)
    or a `BaseException` instance to raise."""

    def __init__(self, script: list[object]) -> None:
        self._script = list(script)
        self.calls: list[Path] = []

    def __call__(self, mq5_path: Path) -> Path:
        self.calls.append(mq5_path)
        call_number = len(self.calls) - 1
        entry = self._script[min(call_number, len(self._script) - 1)]
        if isinstance(entry, BaseException):
            raise entry
        ex5_path = mq5_path.with_suffix(".ex5")
        ex5_path.write_bytes(b"fake-compiled-ex5-bytes")
        return ex5_path


class _FakeSmoke:
    """Fakes `GenerationDeps.smoke_fn`."""

    def __init__(self, script: list[SmokeReport]) -> None:
        self._script = list(script)
        self.calls: list[Path] = []

    def __call__(self, ex5_path: Path) -> SmokeReport:
        self.calls.append(ex5_path)
        call_number = len(self.calls) - 1
        return self._script[min(call_number, len(self._script) - 1)]


class _FakeDiagnostic:
    """Fakes `GenerationDeps.diagnostic_backtest_fn` (Slice 3). `script`
    entries are raw diagnostic-log TEXT strings (a deliberately
    malformed one triggers `DiagnosticParseError` inside the loop,
    never here -- this fake never raises itself)."""

    def __init__(self, script: list[str]) -> None:
        self._script = list(script)
        self.calls: list[Path] = []

    def __call__(self, ex5_path: Path) -> str:
        self.calls.append(ex5_path)
        call_number = len(self.calls) - 1
        return self._script[min(call_number, len(self._script) - 1)]


def _make_signal_eval_line(
    *,
    bar_time: str = "2024.01.02 09:45:00",
    shift: int = 1,
    signal: str = "long",
    own_count: int = 0,
    max_positions: int = 1,
    lot: float = 0.10,
    conditions: dict[str, float] | None = None,
) -> str:
    payload = (
        f"bar_time={bar_time};shift={shift};signal={signal};"
        f"own_count={own_count};max_positions={max_positions};lot={lot}"
    )
    for key, value in (conditions or {}).items():
        payload += f";{key}={value}"
    # G2.2 (`rtb.flow.diagnostics` wire-format bump, `RTB_KERNEL_VERSION`
    # 1.1.0 -> 1.2.0): every emitted line now MUST carry the trailing
    # `end=1` sentinel as its last `;`-delimited segment, or
    # `parse_diagnostic_log()` raises `DiagnosticParseError` -- this fake
    # line-builder mirrors what the real `Signal_Log()` kernel helper
    # appends to every line it emits.
    payload += ";end=1"
    return f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|{payload}"


def _make_two_bar_verifying_log(
    *, conditions: dict[str, float] | None = None, signal: str = "long"
) -> str:
    """Change `rtb-flow-earned-ceiling-and-evidence-floor` (fix round 1,
    Judgment Day FIX 2): TWO `SIGNAL_EVAL` records on two DISTINCT
    `bar_time`s, both matching the same structured acceptance example --
    clears `rtb.flow.semantics.MINIMUM_VERIFIED_MATCHING_BARS` (2), the
    evidence floor this loop's SEMANTIC gate now shares with
    `freeze_and_mint`. Every generation-loop test that needs a genuine
    `GENERATED` success (not merely a `SemanticOutcome.VERIFIED` verdict)
    must use THIS helper rather than a single `_make_signal_eval_line()`
    call, which now only clears the VERDICT, not the mint-equivalent
    floor -- a single matching bar repairs instead of succeeding."""
    return "\n".join(
        (
            _make_signal_eval_line(
                bar_time="2024.01.02 09:45:00", signal=signal, conditions=conditions
            ),
            _make_signal_eval_line(
                bar_time="2024.01.02 10:00:00", signal=signal, conditions=conditions
            ),
        )
    )


def _structured_design() -> StrategyDesign:
    """A design carrying one STRUCTURED `acceptance_example` (Slice 3)
    -- otherwise identical in shape to `_design()`, so SEMANTIC-stage
    tests can drive `ExampleVerdict.VERIFIED`/`REFUTED`/`NOT_OBSERVED`
    deterministically via a crafted diagnostic log."""
    return StrategyDesign(
        schema_version=1,
        strategy_id="flow-slice3-semantic-fixture",
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Moving-average crossover fixture used only by SEMANTIC-stage loop tests.",
        signals=SignalSpec(
            entry_description="Fast MA crosses above the prior bar's value.",
            exit_description="Kernel-managed; no explicit exit signal in this fixture.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=(),
        parameters=(
            ParameterDefinition(
                name="FastPeriod",
                type=ParameterType.INT,
                default=10,
                minimum=2,
                maximum=50,
                step=1,
                optimizable=True,
            ),
        ),
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-structured",
                given="fast MA crosses above the prior bar's value",
                expect="opens long",
                conditions={"fast_ma": 1.2345},
                expected_long_signal=True,
            ),
        ),
    )


_GOOD_SOURCE = _read_fixture("good.mq5")
# JD-002: a design that declares ANY `expected_exit` acceptance example and
# whose source never references the literal `exit` key fails the
# FAIL-severity `EXIT_EXPECTATION_UNREFERENCED` static check
# (`rtb.flow.staticcheck`) -- an UNFULFILLABLE declaration. `good.mq5` alone
# never references it, so the zero-match fixtures below use this variant: a
# string literal's CONTENT survives into `comment_free_view` (unlike a
# comment), satisfying `\bexit\b` without disturbing any other static-check
# row `good.mq5` already passes. Mirrors the identical fixture in
# `test_flow_verification.py` -- the exit reference must satisfy the SAME
# static rule at both gates, never weaken it.
_GOOD_SOURCE_WITH_EXIT_REFERENCE = _GOOD_SOURCE.replace(
    "input int FastPeriod = 10;",
    'input int FastPeriod = 10;\n\nstring g_exit_note = "exit";',
)
_STRUCTURAL_BAD_SOURCE = "// missing every kernel include and every reserved input\nvoid OnTick(){}"
_STATIC_BAD_SOURCE = _read_fixture("bad_newbar_gate.mq5")


class TestGenerationLimitsFailClosed:
    def test_rejects_bool_max_code_attempts(self) -> None:
        with pytest.raises(GenerationConfigError):
            GenerationLimits(
                max_code_attempts=True,
                max_compile_repairs=0,
                max_static_repairs=0,
                max_smoke_repairs=0,
                max_semantic_repairs=0,
            )

    def test_rejects_negative_max_compile_repairs(self) -> None:
        with pytest.raises(GenerationConfigError):
            GenerationLimits(
                max_code_attempts=1,
                max_compile_repairs=-1,
                max_static_repairs=0,
                max_smoke_repairs=0,
                max_semantic_repairs=0,
            )

    def test_rejects_nan_shaped_max_static_repairs(self) -> None:
        with pytest.raises(GenerationConfigError):
            GenerationLimits(
                max_code_attempts=1,
                max_compile_repairs=0,
                max_static_repairs=float("nan"),
                max_smoke_repairs=0,
                max_semantic_repairs=0,
            )

    def test_rejects_max_code_attempts_below_one(self) -> None:
        with pytest.raises(GenerationConfigError):
            GenerationLimits(
                max_code_attempts=0,
                max_compile_repairs=0,
                max_static_repairs=0,
                max_smoke_repairs=0,
                max_semantic_repairs=0,
            )

    def test_rejects_bool_max_semantic_repairs(self) -> None:
        with pytest.raises(GenerationConfigError):
            GenerationLimits(
                max_code_attempts=1,
                max_compile_repairs=0,
                max_static_repairs=0,
                max_smoke_repairs=0,
                max_semantic_repairs=True,
            )

    def test_accepts_valid_limits(self) -> None:
        limits = GenerationLimits(
            max_code_attempts=1,
            max_compile_repairs=0,
            max_static_repairs=0,
            max_smoke_repairs=0,
            max_semantic_repairs=0,
        )
        assert limits.max_code_attempts == 1


class TestWorkspaceRootStaysUnderBackendVar:
    def test_default_workspace_root_resolves_under_backend_var(self) -> None:
        backend_var = DEFAULT_WORKSPACE_ROOT.parents[0]
        assert backend_var.name == "var"
        assert DEFAULT_WORKSPACE_ROOT.is_relative_to(backend_var)

    def test_scaffold_refuses_a_path_traversal_candidate_id(self, tmp_path: Path) -> None:
        with pytest.raises(ProjectLayoutError):
            scaffold_project(
                _design(),
                "../../escape",
                workspace_root=tmp_path / "generation",
                kernel_root=_KERNEL_ROOT,
            )

    def test_scaffold_refuses_an_absolute_path_candidate_id(self, tmp_path: Path) -> None:
        with pytest.raises(ProjectLayoutError):
            scaffold_project(
                _design(),
                "C:/evil",
                workspace_root=tmp_path / "generation",
                kernel_root=_KERNEL_ROOT,
            )


class TestScaffoldProjectIsByteIdentical:
    def test_workspace_identity_can_differ_from_candidate_identity(self, tmp_path: Path) -> None:
        project_dir = scaffold_project(
            _design(),
            "candidate-identity",
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
            workspace_id="design-identity",
        )

        assert project_dir.name == "design-identity"
        manifest = json.loads((project_dir / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["candidate_id"] == "candidate-identity"

    def test_workspace_alias_refuses_a_concurrent_owner_before_scaffolding(
        self, tmp_path: Path
    ) -> None:
        workspace_root = tmp_path / "generation"

        with generation_module._claim_workspace(
            workspace_root, "shared-design", "first-candidate"
        ):
            with pytest.raises(WorkspaceOwnershipError, match="owned by another process"):
                scaffold_project(
                    _design(),
                    "different-candidate",
                    workspace_root=workspace_root,
                    kernel_root=_KERNEL_ROOT,
                    workspace_id="shared-design",
                )

        assert not (workspace_root / "shared-design").exists()

    def test_generation_loop_holds_workspace_ownership_until_the_run_returns(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        workspace_root = tmp_path / "generation"
        sentinel = object()

        def owned_run(*args: object, **kwargs: object) -> object:
            with pytest.raises(WorkspaceOwnershipError):
                scaffold_project(
                    _design(),
                    "competing-candidate",
                    workspace_root=workspace_root,
                    kernel_root=_KERNEL_ROOT,
                    workspace_id="shared-design",
                )
            return sentinel

        monkeypatch.setattr(generation_module, "_run_generation_loop_owned", owned_run)
        deps = GenerationDeps(
            generate_mq5_fn=lambda design, feedback: "",
            compile_fn=lambda path: path,
            smoke_fn=lambda path: SmokeReport(passed=False, trades=0),
            diagnostic_backtest_fn=lambda path: "",
        )

        result = run_generation_loop(
            _design(),
            "candidate-identity",
            deps,
            _GENEROUS_LIMITS,
            workspace_root=workspace_root,
            kernel_root=_KERNEL_ROOT,
            workspace_id="shared-design",
        )

        assert result is sentinel

    def test_repeated_scaffold_produces_identical_content(self, tmp_path: Path) -> None:
        design = _design()
        workspace_root = tmp_path / "generation"

        first_dir = scaffold_project(
            design, "cand-001", workspace_root=workspace_root, kernel_root=_KERNEL_ROOT
        )
        first_manifest = (first_dir / "manifest.json").read_bytes()
        first_params = (first_dir / "params.json").read_bytes()
        first_design_json = (first_dir / "strategy_design.json").read_bytes()

        second_dir = scaffold_project(
            design, "cand-001", workspace_root=workspace_root, kernel_root=_KERNEL_ROOT
        )

        assert second_dir == first_dir
        assert (second_dir / "manifest.json").read_bytes() == first_manifest
        assert (second_dir / "params.json").read_bytes() == first_params
        assert (second_dir / "strategy_design.json").read_bytes() == first_design_json

    def test_scaffold_copies_all_five_kernel_files(self, tmp_path: Path) -> None:
        project_dir = scaffold_project(
            _design(), "cand-002", workspace_root=tmp_path / "generation", kernel_root=_KERNEL_ROOT
        )
        include_dir = project_dir / "Include" / "RTB"
        for filename in (
            "StrategyContext.mqh",
            "PositionOwnership.mqh",
            "RiskSizing.mqh",
            "TradeManagement.mqh",
            "SignalLogger.mqh",
        ):
            assert (include_dir / filename).is_file()


class TestScaffoldRemovesStaleExpertsArtifacts:
    """Coverage-gap remediation (round 2, item 3b) -- no production
    change: `scaffold_project()`'s task-9 stale-artifact removal (the
    `for stale_path in (stale_mq5_path, stale_ex5_path)` loop) previously
    had no direct test. Proves a pre-existing `Experts/<id>.mq5`/`.ex5`
    pair left over from a PRIOR generation-attempt sequence is actually
    removed on re-scaffold for the SAME candidate_id."""

    def test_stale_mq5_and_ex5_removed_on_rescaffold(self, tmp_path: Path) -> None:
        design = _design()
        workspace_root = tmp_path / "generation"

        project_dir = scaffold_project(
            design, "cand-stale", workspace_root=workspace_root, kernel_root=_KERNEL_ROOT
        )
        stale_mq5 = project_dir / "Experts" / f"{design.strategy_id}.mq5"
        stale_ex5 = stale_mq5.with_suffix(".ex5")
        stale_mq5.write_text("// stale generated source from a prior attempt\n", encoding="utf-8")
        stale_ex5.write_bytes(b"stale-compiled-bytes")
        assert stale_mq5.is_file()
        assert stale_ex5.is_file()

        rescaffolded_dir = scaffold_project(
            design, "cand-stale", workspace_root=workspace_root, kernel_root=_KERNEL_ROOT
        )

        assert rescaffolded_dir == project_dir
        assert not stale_mq5.exists()
        assert not stale_ex5.exists()


class TestGenerationLoopSuccessPath:
    def test_first_attempt_success(self, tmp_path: Path) -> None:
        # Audit finding F8 (Judgment Day round 2): `_design()`'s prose-
        # only acceptance example always evaluates to `NOT_APPLICABLE`,
        # which the SEMANTIC gate no longer treats as success (see
        # `TestSemanticStageNotApplicableNowGatesLikeMint` below) -- a
        # genuine "first attempt reaches GENERATED" proof now needs a
        # design/diagnostic pair that actually reaches `VERIFIED`. Fix
        # round 1, Judgment Day FIX 2: reaching `GENERATED` ALSO requires
        # clearing the evidence floor, so this uses
        # `_make_two_bar_verifying_log()` (two distinct bars), not a
        # single-bar `_make_signal_eval_line()` call.
        design = _structured_design()
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        diagnostic = _FakeDiagnostic(
            [_make_two_bar_verifying_log(conditions={"fast_ma": 1.2345}, signal="long")]
        )
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=diagnostic,
        )

        result = run_generation_loop(
            design,
            "cand-success",
            deps,
            _GENEROUS_LIMITS,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATED
        assert result.attempts == 1
        assert result.failed_stage is None
        assert result.ex5_path is not None
        assert result.ex5_path.is_file()
        assert all(count == 0 for count in result.repairs.values())

        manifest_text = (result.project_dir / "manifest.json").read_text(encoding="utf-8")
        assert '"status": "generated"' in manifest_text


class TestGenerationLoopExhaustion:
    def test_max_code_attempts_exhausted_fails_at_structural(self, tmp_path: Path) -> None:
        generator = _FakeGenerator([_STRUCTURAL_BAD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )
        limits = GenerationLimits(
            max_code_attempts=3,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=5,
            max_semantic_repairs=5,
        )

        result = run_generation_loop(
            _design(),
            "cand-structural-fail",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        assert result.failed_stage is GenerationStage.STRUCTURAL
        assert result.attempts == 3
        assert result.ex5_path is None

    def test_max_compile_repairs_exhausted_fails_at_compile(self, tmp_path: Path) -> None:
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([CompileError("bad EA"), CompileError("still bad")])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=1,
            max_static_repairs=5,
            max_smoke_repairs=5,
            max_semantic_repairs=5,
        )

        result = run_generation_loop(
            _design(),
            "cand-compile-fail",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        assert result.failed_stage is GenerationStage.COMPILE
        assert result.attempts == 2
        assert result.repairs[GenerationStage.COMPILE] == 1

    def test_max_static_repairs_exhausted_fails_at_static(self, tmp_path: Path) -> None:
        generator = _FakeGenerator([_STATIC_BAD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=0,
            max_smoke_repairs=5,
            max_semantic_repairs=5,
        )

        result = run_generation_loop(
            _design(),
            "cand-static-fail",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        assert result.failed_stage is GenerationStage.STATIC
        assert result.attempts == 1
        assert result.repairs[GenerationStage.STATIC] == 0
        assert compiler.calls == []

    def test_max_smoke_repairs_exhausted_fails_at_smoke(self, tmp_path: Path) -> None:
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke(
            [SmokeReport(passed=False, trades=0), SmokeReport(passed=False, trades=0)]
        )
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=1,
            max_semantic_repairs=5,
        )

        result = run_generation_loop(
            _design(),
            "cand-smoke-fail",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        assert result.failed_stage is GenerationStage.SMOKE
        assert result.attempts == 2
        assert result.repairs[GenerationStage.SMOKE] == 1


class TestFeedbackThreading:
    def test_second_attempt_receives_first_attempts_feedback(self, tmp_path: Path) -> None:
        # Audit finding F8 (Judgment Day round 2): `_design()`'s prose-
        # only acceptance example always evaluates to `NOT_APPLICABLE`,
        # which would now ALSO consume a SEMANTIC repair on attempt 2,
        # breaking this test's own "exactly one feedback entry, from
        # COMPILE" assertion below for reasons unrelated to what this
        # test actually covers -- a structured design whose diagnostic
        # log VERIFIES AND clears the evidence floor (fix round 1,
        # Judgment Day FIX 2 -- `_make_two_bar_verifying_log()`) keeps the
        # SEMANTIC stage out of the picture entirely.
        design = _structured_design()
        generator = _FakeGenerator([_GOOD_SOURCE, _GOOD_SOURCE])
        compiler = _FakeCompiler([CompileError("first attempt fails"), True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        diagnostic = _FakeDiagnostic(
            [_make_two_bar_verifying_log(conditions={"fast_ma": 1.2345}, signal="long")]
        )
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=diagnostic,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=5,
            max_semantic_repairs=5,
        )

        result = run_generation_loop(
            design,
            "cand-feedback",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATED
        assert generator.received_feedback[0] == ()
        assert generator.received_feedback[1] != ()
        assert generator.received_feedback[1][0].stage is GenerationStage.COMPILE
        assert len(result.feedback_history) == 1


class TestCompileLaunchErrorPropagatesUnchanged:
    def test_compile_launch_error_is_reraised_and_consumes_no_repair_budget(
        self, tmp_path: Path
    ) -> None:
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([CompileLaunchError("MetaEditor never produced a log")])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )

        with pytest.raises(CompileLaunchError):
            run_generation_loop(
                _design(),
                "cand-launch-error",
                deps,
                _GENEROUS_LIMITS,
                workspace_root=tmp_path / "generation",
                kernel_root=_KERNEL_ROOT,
            )

        assert len(compiler.calls) == 1


class TestKernelIntegrityDrift:
    def test_tampered_kernel_copy_raises_kernel_integrity_error(self, tmp_path: Path) -> None:
        workspace_root = tmp_path / "generation"
        project_dir = scaffold_project(
            _design(), "cand-drift", workspace_root=workspace_root, kernel_root=_KERNEL_ROOT
        )
        tampered_path = project_dir / "Include" / "RTB" / "TradeManagement.mqh"
        tampered_path.write_bytes(b"// tampered kernel content\n")

        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )

        with pytest.raises(KernelIntegrityError):
            run_generation_loop(
                _design(),
                "cand-drift",
                deps,
                _GENEROUS_LIMITS,
                workspace_root=workspace_root,
                kernel_root=_KERNEL_ROOT,
            )


class TestRealCompileAdapterStagingGuard:
    """Task 5.1 -- a fake out-of-tree `staging_root` is refused
    fail-closed BEFORE `compile_ea()` (and therefore MetaEditor) is
    ever reached; no real terminal is required for this test."""

    def test_out_of_tree_staging_root_is_refused(self, tmp_path: Path) -> None:
        terminal = TerminalConfig(
            id="research_01",
            path="C:/MT5/Research-01/terminal64.exe",
            mode=Mode.RESEARCH,
            installed=False,
        )
        registry = TerminalRegistry([terminal])
        approved = approve(registry, "research_01")

        out_of_tree_staging_root = tmp_path / "not-under-the-research-tree"
        out_of_tree_staging_root.mkdir()

        with pytest.raises(GenerationConfigError):
            make_real_compile_fn(approved, out_of_tree_staging_root)


class TestSafeRmtreeContainmentGuard:
    """Coverage-gap remediation (round 2, item 3a) -- no production
    change: directly exercises `_safe_rmtree()`'s containment guard
    (task 11 remediation) -- accepts a path inside its own dedicated
    `owned_root`, refuses one outside it -- without constructing a real
    terminal or invoking either adapter factory."""

    def test_refuses_path_outside_owned_root(self, tmp_path: Path) -> None:
        owned_root = tmp_path / "rtb-generation"
        owned_root.mkdir()
        outside_dir = tmp_path / "outside"
        outside_dir.mkdir()

        with pytest.raises(GenerationConfigError):
            _safe_rmtree(outside_dir, owned_root=owned_root)

        assert outside_dir.is_dir()  # never removed by the refused call

    def test_accepts_path_inside_owned_root(self, tmp_path: Path) -> None:
        owned_root = tmp_path / "rtb-generation"
        inside_dir = owned_root / "cand-001"
        inside_dir.mkdir(parents=True)

        _safe_rmtree(inside_dir, owned_root=owned_root)

        assert not inside_dir.exists()


@pytest.mark.parametrize(
    "source",
    [
        re.sub(r"void OnDeinit\(const int reason\).*?\n  }", "", _GOOD_SOURCE, flags=re.S),
        _GOOD_SOURCE.replace("int OnInit()", "int NotOnInit()"),
        _GOOD_SOURCE.replace("void OnTick()", "void NotOnTick()"),
        _GOOD_SOURCE.replace("void OnDeinit(const int reason)", "void OnDeinit(int reason)"),
        re.sub(
            r"void OnDeinit\(const int reason\).*?\n  }",
            "// void OnDeinit(const int reason)", _GOOD_SOURCE, flags=re.S,
        ),
        re.sub(
            r"void OnDeinit\(const int reason\).*?\n  }",
            "void OnDeinit(const int reason);", _GOOD_SOURCE, flags=re.S,
        ),
        _GOOD_SOURCE + "\nvoid OnDeinit(const int reason) {}\n",
        _GOOD_SOURCE + "\nint OnInit() { return INIT_SUCCEEDED; }\n",
        _GOOD_SOURCE + "\nvoid OnTick() {}\n",
    ],
    ids=[
        "missing-deinit", "missing-init", "missing-tick", "noncanonical-deinit",
        "comment-only-deinit", "deinit-prototype", "duplicate-deinit", "duplicate-init",
        "duplicate-tick",
    ],
)
def test_incomplete_or_duplicate_lifecycle_stops_before_compile(
    tmp_path: Path, source: str
) -> None:
    compiler = _FakeCompiler([True])
    smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
    deps = GenerationDeps(
        generate_mq5_fn=_FakeGenerator([source]),
        compile_fn=compiler,
        smoke_fn=smoke,
        diagnostic_backtest_fn=_default_diagnostic_fn,
    )
    result = run_generation_loop(
        _design(),
        "cand-lifecycle-shape",
        deps,
        GenerationLimits(
            max_code_attempts=1,
            max_compile_repairs=0,
            max_static_repairs=0,
            max_smoke_repairs=0,
            max_semantic_repairs=0,
        ),
        workspace_root=tmp_path / "generation",
        kernel_root=_KERNEL_ROOT,
    )
    assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
    assert result.failed_stage is GenerationStage.STRUCTURAL
    assert compiler.calls == []
    assert smoke.calls == []
    if "// void OnDeinit(const int reason)" not in source and (
        "void OnDeinit(const int reason);" not in source
    ):
        with pytest.raises(
            TickAttestationError, match="generated source requires one complete lifecycle"
        ):
            instrument_mql_lifecycle(source, generation_input_sha256="a" * 64)


def test_neutral_deinit_generated_source_is_wrapped_for_attestation(tmp_path: Path) -> None:
    source = re.sub(
        r"void OnDeinit\(const int reason\).*?\n  }",
        "void OnDeinit(const int reason) {}",
        _GOOD_SOURCE,
        flags=re.S,
    )
    # Keep the fixture's handle-release static requirement without changing the handler.
    source = source.replace(
        "return INIT_SUCCEEDED;", "IndicatorRelease(g_ma_handle);\n   return INIT_SUCCEEDED;"
    )
    compiler = _FakeCompiler([True])
    deps = GenerationDeps(
        generate_mq5_fn=_FakeGenerator([source]),
        compile_fn=compiler,
        smoke_fn=_FakeSmoke([SmokeReport(passed=True, trades=5)]),
        diagnostic_backtest_fn=_FakeDiagnostic(
            [_make_two_bar_verifying_log(conditions={"fast_ma": 1.2345})]
        ),
    )
    result = run_generation_loop(
        _structured_design(), "cand-neutral-deinit", deps, _GENEROUS_LIMITS,
        workspace_root=tmp_path / "generation", kernel_root=_KERNEL_ROOT,
    )
    assert result.kind is GenerationOutcomeKind.GENERATED
    wrapped = instrument_mql_lifecycle(source, generation_input_sha256="a" * 64)
    assert "void RTBUserOnDeinit(const int reason) {}" in wrapped
    assert "RTBUserOnDeinit(reason);" in wrapped
    assert "return RTBUserOnInit();" in wrapped
    assert "RTBUserOnTick();" in wrapped


class TestFailedStageTracksActualLastFailure:
    """Task 8 remediation: `failed_stage` on `max_code_attempts`
    exhaustion must be the ACTUAL last-failed stage
    (`feedback_history[-1].stage`), not a hardcoded STRUCTURAL --
    reproduced here with a candidate that keeps failing at COMPILE
    without ever hitting COMPILE's OWN (generous) repair cap."""

    def test_compile_repeatedly_fails_below_its_own_cap(self, tmp_path: Path) -> None:
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([CompileError("bad EA"), CompileError("still bad")])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )
        limits = GenerationLimits(
            max_code_attempts=2,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=5,
            max_semantic_repairs=5,
        )

        result = run_generation_loop(
            _design(),
            "cand-compile-under-cap",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        assert result.failed_stage is GenerationStage.COMPILE
        assert result.attempts == 2


class TestNoStaleEx5RemainsAfterFailure:
    """Task 9 remediation: a failed workspace must never keep a working
    `.ex5` binary -- a STATIC/SMOKE-stage failure happens AFTER compile
    already produced one on that (and possibly an earlier) attempt."""

    def test_static_stage_failure_leaves_no_ex5(self, tmp_path: Path) -> None:
        generator = _FakeGenerator([_STATIC_BAD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=0,
            max_smoke_repairs=5,
            max_semantic_repairs=5,
        )

        result = run_generation_loop(
            _design(),
            "cand-static-fail-no-ex5",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        assert result.failed_stage is GenerationStage.STATIC
        ex5_path = result.project_dir / "Experts" / "flow-slice2-fixture.ex5"
        assert not ex5_path.exists()

    def test_smoke_stage_failure_leaves_no_ex5(self, tmp_path: Path) -> None:
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True, True])
        smoke = _FakeSmoke(
            [SmokeReport(passed=False, trades=0), SmokeReport(passed=False, trades=0)]
        )
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=1,
            max_semantic_repairs=5,
        )

        result = run_generation_loop(
            _design(),
            "cand-smoke-fail-no-ex5",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        assert result.failed_stage is GenerationStage.SMOKE
        ex5_path = result.project_dir / "Experts" / "flow-slice2-fixture.ex5"
        assert not ex5_path.exists()


class TestFailedManifestCarriesStageEvidence:
    """Task 10 remediation: the FAILED manifest carries `failed_stage`,
    per-stage `repairs`, and the terminal feedback messages."""

    def test_failed_manifest_has_failed_stage_repairs_and_feedback(self, tmp_path: Path) -> None:
        # `max_static_repairs=1` -- the first STATIC failure is repaired
        # (recorded as feedback), the second (repairs[STATIC] == 1 >= 1)
        # is terminal.
        #
        # M2a (design.md ledger, cross-agent Judgment Day round 1): this
        # test used to assert `len(manifest["feedback"]) == 1` -- that
        # encoded the very bug M2a closes. `_fail(stage)` used to return
        # straight from the repair-cap check WITHOUT ever recording the
        # terminal attempt's own feedback, so the SECOND (terminal)
        # STATIC failure's message never reached `feedback_history`/the
        # failed manifest's own "feedback" list -- only the FIRST
        # (repaired) attempt's message ever showed up, even though TWO
        # attempts genuinely failed at STATIC. The fix records the
        # terminal failure's own feedback before writing the manifest, so
        # the manifest now correctly carries BOTH entries: the repaired
        # first attempt and the terminal second attempt.
        generator = _FakeGenerator([_STATIC_BAD_SOURCE])
        compiler = _FakeCompiler([True, True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=1,
            max_smoke_repairs=5,
            max_semantic_repairs=5,
        )

        result = run_generation_loop(
            _design(),
            "cand-manifest-evidence",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        manifest = json.loads((result.project_dir / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["failed_stage"] == "static"
        assert manifest["repairs"]["static"] == 1
        assert len(manifest["feedback"]) == 2
        assert manifest["feedback"][0]["stage"] == "static"
        assert manifest["feedback"][0]["messages"]
        # M2a: the SECOND (terminal) attempt's own feedback is now also
        # recorded -- proving the fix, not just the pre-existing repair.
        assert manifest["feedback"][1]["stage"] == "static"
        assert manifest["feedback"][1]["messages"]
        # Every STATIC repair message must LOCATE its finding. Some codes
        # name the offending text (EXTRA_INCLUDE carries the include
        # path), but others are purely positional -- LINE_CONTINUATION
        # says only that a splice exists somewhere -- so without the line
        # the generator guesses which line to repair and each wrong guess
        # costs one of `max_static_repairs`.
        assert all(
            re.search(r"^\w+ \(line \d+\): ", message)
            for entry in manifest["feedback"]
            for message in entry["messages"]
        )


class TestSemanticStageSuccessPath:
    """Task 7.1-7.2 -- `VERIFIED` lets the attempt proceed to `GENERATED`,
    and `traceability.json` is written well-formed on the success path.
    (Originally `VERIFIED` AND `NOT_APPLICABLE` both proceeded to
    success; audit finding F8, Judgment Day round 2, moved
    `NOT_APPLICABLE` to `TestSemanticStageNotApplicableNowGatesLikeMint`
    below -- see that class's docstring for why.) Fix round 1, Judgment
    Day FIX 2: `VERIFIED` alone is no longer sufficient -- the evidence
    floor must ALSO clear, so this uses `_make_two_bar_verifying_log()`."""

    def test_verified_outcome_reaches_generated_and_writes_traceability(
        self, tmp_path: Path
    ) -> None:
        design = _structured_design()
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        diagnostic = _FakeDiagnostic(
            [_make_two_bar_verifying_log(conditions={"fast_ma": 1.2345})]
        )
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=diagnostic,
        )

        result = run_generation_loop(
            design,
            "cand-semantic-verified",
            deps,
            _GENEROUS_LIMITS,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATED
        traceability_path = result.project_dir / "traceability.json"
        assert traceability_path.is_file()
        entries = json.loads(traceability_path.read_text(encoding="utf-8"))
        assert len(entries) == 5  # 4 fixed rows + 1 structured acceptance example
        example_row = next(row for row in entries if row["code_ref"] == "ex-structured")
        assert example_row["semantic_verdict"] == "VERIFIED"


class TestSemanticStageNotApplicableNowGatesLikeMint:
    """Audit finding F8 (Judgment Day round 2): `freeze_and_mint`
    (`rtb.flow.verification`, audit finding G2.3) refuses to mint a
    `SemanticOutcome.NOT_APPLICABLE` design, but this loop's own SEMANTIC
    gate used to let `NOT_APPLICABLE` proceed straight to `GENERATED` --
    so a design with only prose-only acceptance examples could "succeed"
    generation and then be PERMANENTLY unmintable (`acceptance_examples`
    is write-once after `register_strategy_design`, migration 016, and
    `write_project_file` only ever rewrites `.mq5` source -- no repair
    path existed at all). The two gates now agree: `NOT_APPLICABLE`
    feeds repair feedback exactly like `REFUTED`/`INCONCLUSIVE`."""

    def test_not_applicable_outcome_now_exhausts_to_generation_failed_with_actionable_message(
        self, tmp_path: Path
    ) -> None:
        # `_design()` -- the Slice 1/2 default shape, prose-only
        # acceptance example -- can NEVER produce a structured verdict no
        # matter how many attempts run (the outcome is purely a function
        # of `design.acceptance_examples`, invariant across attempts), so
        # this exhausts deterministically once `max_semantic_repairs` is
        # spent, not by chance. `max_semantic_repairs=1` (rather than 0)
        # so the FIRST attempt is repaired (recording an actionable
        # feedback entry, mirrors `TestSemanticStageRepairLoop`'s own
        # `max_semantic_repairs=1` pattern for REFUTED) and the SECOND is
        # terminal -- proving the message is actually attached to the
        # failure, not merely that a failure with an empty feedback
        # trail occurred.
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=5,
            max_semantic_repairs=1,
        )

        result = run_generation_loop(
            _design(),
            "cand-semantic-not-applicable",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        assert result.failed_stage is GenerationStage.SEMANTIC
        assert result.attempts == 2
        assert result.ex5_path is None
        assert result.feedback_history
        assert result.feedback_history[-1].stage is GenerationStage.SEMANTIC
        assert any(
            "machine-checkable acceptance example" in message
            for message in result.feedback_history[-1].messages
        )

    def test_not_applicable_outcome_consumes_semantic_repair_budget_before_failing(
        self, tmp_path: Path
    ) -> None:
        """Control: with repair budget available, `NOT_APPLICABLE`
        behaves exactly like `REFUTED`/`INCONCLUSIVE` -- it is repaired
        (not immediately terminal) until the budget is exhausted."""
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=5,
            max_semantic_repairs=2,
        )

        result = run_generation_loop(
            _design(),
            "cand-semantic-not-applicable-budget",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        assert result.failed_stage is GenerationStage.SEMANTIC
        assert result.repairs[GenerationStage.SEMANTIC] == 2
        assert result.attempts == 3


class TestSemanticStageRepairLoop:
    """Task 7.3 -- `REFUTED`/`INCONCLUSIVE` feed repair feedback and
    consume `max_semantic_repairs`, exhausting to
    `GENERATION_FAILED(failed_stage=SEMANTIC)`."""

    def test_refuted_outcome_repairs_then_exhausts_to_generation_failed(
        self, tmp_path: Path
    ) -> None:
        design = _structured_design()
        generator = _FakeGenerator([_GOOD_SOURCE, _GOOD_SOURCE])
        compiler = _FakeCompiler([True, True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5), SmokeReport(passed=True, trades=5)])
        refuting_log = _make_signal_eval_line(conditions={"fast_ma": 1.2345}, signal="short")
        diagnostic = _FakeDiagnostic([refuting_log, refuting_log])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=diagnostic,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=5,
            max_semantic_repairs=1,
        )

        result = run_generation_loop(
            design,
            "cand-semantic-refuted",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        assert result.failed_stage is GenerationStage.SEMANTIC
        assert result.repairs[GenerationStage.SEMANTIC] == 1
        assert generator.received_feedback[1] != ()
        assert generator.received_feedback[1][0].stage is GenerationStage.SEMANTIC
        assert any(
            "ex-structured: REFUTED" in message
            for message in generator.received_feedback[1][0].messages
        )

    def test_inconclusive_outcome_repairs_then_exhausts_to_generation_failed(
        self, tmp_path: Path
    ) -> None:
        design = _structured_design()
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        never_matching_log = _make_signal_eval_line(conditions={"fast_ma": 99.0})
        diagnostic = _FakeDiagnostic([never_matching_log])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=diagnostic,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=5,
            max_semantic_repairs=0,
        )

        result = run_generation_loop(
            design,
            "cand-semantic-inconclusive",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        assert result.failed_stage is GenerationStage.SEMANTIC


class TestSemanticStageEvidenceFloorAgreesWithMintGate:
    """Fix round 1, Judgment Day FIX 2: F2 (`rtb.flow.verification.
    freeze_and_mint`'s evidence floor) added a mint-gate rejection with
    NO counterpart in this loop's own SEMANTIC gate, reintroducing the
    exact gate-disagreement class audit finding F8 already closed for
    `NOT_APPLICABLE` -- a `VERIFIED` design whose only matching evidence
    rests on a SINGLE bar used to reach `GENERATED` here and then be
    refused by `freeze_and_mint`. UNLIKE `NOT_APPLICABLE` (invariant
    across attempts), a singleton match count is REPAIRABLE, so it is
    routed through the ordinary repair/feedback path, exactly like
    `REFUTED`/`INCONCLUSIVE`, never treated as a deterministic
    exhaustion."""

    def test_singleton_verified_evidence_repairs_instead_of_succeeding(
        self, tmp_path: Path
    ) -> None:
        design = _structured_design()
        generator = _FakeGenerator([_GOOD_SOURCE, _GOOD_SOURCE])
        compiler = _FakeCompiler([True, True])
        smoke = _FakeSmoke(
            [SmokeReport(passed=True, trades=5), SmokeReport(passed=True, trades=5)]
        )
        # ONE matching bar, every attempt -- clears the VERDICT lattice
        # (`VERIFIED`) but never the evidence floor.
        singleton_verifying_log = _make_signal_eval_line(
            conditions={"fast_ma": 1.2345}, signal="long"
        )
        diagnostic = _FakeDiagnostic([singleton_verifying_log, singleton_verifying_log])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=diagnostic,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=5,
            max_semantic_repairs=1,
        )

        result = run_generation_loop(
            design,
            "cand-semantic-singleton-floor",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        assert result.failed_stage is GenerationStage.SEMANTIC
        assert result.repairs[GenerationStage.SEMANTIC] == 1
        assert generator.received_feedback[1] != ()
        assert generator.received_feedback[1][0].stage is GenerationStage.SEMANTIC
        assert any(
            "distinct matching bars" in message
            for message in generator.received_feedback[1][0].messages
        )

    def test_two_matching_bars_clears_the_floor_and_succeeds(self, tmp_path: Path) -> None:
        """Control: the SAME design, with a diagnostic log resting on TWO
        DISTINCT matching bars instead of one, reaches `GENERATED` --
        `2` is the floor, not an unreachable one."""
        design = _structured_design()
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        diagnostic = _FakeDiagnostic(
            [_make_two_bar_verifying_log(conditions={"fast_ma": 1.2345}, signal="long")]
        )
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=diagnostic,
        )

        result = run_generation_loop(
            design,
            "cand-semantic-two-bar-floor",
            deps,
            _GENEROUS_LIMITS,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATED
        assert result.repairs[GenerationStage.SEMANTIC] == 0


# -- JD-002 (`odd/tasks/initial-authoring-corrections.md`): the generation
# loop's own SEMANTIC gate must refuse a design whose DECLARED exit claim no
# observed bar ever matched. The shared predicate is
# `unobserved_declared_exit_ids()` in `rtb.flow.semantics` -- the same
# one-predicate discipline audit finding F8 established -- and its own
# behaviour is pinned by `test_flow_semantics.py`; this file pins what the
# NATIVE loop does with it.
def _declared_exit_zero_match_design(*, expected_exit: bool) -> StrategyDesign:
    """`_structured_design()`'s satisfied entry example plus ONE declared exit
    example whose condition key (`slow_ma`) no observed bar ever carries -- so
    it can only land at `ExampleVerdict.NOT_OBSERVED`, never at
    `EXIT_UNOBSERVED` (which needs condition-matching bars that never carried
    the `exit` key). Both polarities are declared: `False` is as much a claim
    as `True`."""
    base = _structured_design()
    return base.model_copy(
        update={
            "acceptance_examples": base.acceptance_examples
            + (
                AcceptanceExample(
                    example_id="ex-exit",
                    given="slow MA crosses back below the prior bar's value",
                    expect="the position is closed",
                    conditions={"slow_ma": 9.9999},
                    expected_exit=expected_exit,
                ),
            )
        }
    )


class TestSemanticStageDeclaredExitZeroMatch:
    """JD-002 at the generation loop: the SAME design that reaches
    `GENERATED` today (one satisfied example clears the evidence floor, the
    outcome is `VERIFIED`, structural checks pass) carries a declared exit
    claim with ZERO matching bars. This is a REPAIRABLE evidence gap, so it
    must travel the ordinary per-stage repair/feedback path -- never a
    deterministic exhaustion -- and the loop must fail at SEMANTIC instead of
    reporting success for proof nobody produced."""

    @pytest.mark.parametrize("expected_exit", [True, False])
    def test_declared_exit_zero_match_fails_the_semantic_gate(
        self, tmp_path: Path, expected_exit: bool
    ) -> None:
        design = _declared_exit_zero_match_design(expected_exit=expected_exit)
        # Every external boundary is faked; the diagnostic TEXT is parsed by
        # the REAL `parse_diagnostic_log()` and evaluated by the REAL
        # `evaluate_semantics()` inside the loop, so the assertion below is
        # about production's own verdict, never a substitution.
        generator = _FakeGenerator(
            [_GOOD_SOURCE_WITH_EXIT_REFERENCE, _GOOD_SOURCE_WITH_EXIT_REFERENCE]
        )
        compiler = _FakeCompiler([True, True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)] * 2)
        # TWO distinct bars matching `ex-entry` ONLY: `ex-exit`'s `slow_ma`
        # condition key never appears, so its claim is never exercised.
        entry_only_log = _make_two_bar_verifying_log(
            conditions={"fast_ma": 1.2345}, signal="long"
        )
        diagnostic = _FakeDiagnostic([entry_only_log, entry_only_log])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=diagnostic,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=5,
            max_semantic_repairs=1,
        )

        result = run_generation_loop(
            design,
            "cand-declared-exit-zero-match",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        assert result.failed_stage is GenerationStage.SEMANTIC
        assert result.repairs[GenerationStage.SEMANTIC] == 1
        feedback = generator.received_feedback[1][0]
        assert feedback.stage is GenerationStage.SEMANTIC
        assert any("ex-exit" in message for message in feedback.messages)


class TestSemanticStageParseErrorConsumesRepairBudget:
    """Task 7.4 -- a `DiagnosticParseError` is caught inside the loop
    and consumes `max_semantic_repairs`, exactly like a
    structural/verdict failure -- never propagated."""

    def test_malformed_diagnostic_log_consumes_semantic_repair_budget(self, tmp_path: Path) -> None:
        # Audit finding F8 (Judgment Day round 2): the SECOND log used to
        # be `_DEFAULT_DIAGNOSTIC_LOG`, which evaluates against `_design()`'s
        # prose-only acceptance example to `NOT_APPLICABLE` -- no longer a
        # success outcome. This test's own purpose (a `DiagnosticParseError`
        # consumes repair budget exactly like a verdict failure, then a
        # LATER attempt still reaches GENERATED) needs the second attempt
        # to reach a genuine `VERIFIED` instead, via a structured design.
        # Fix round 1, Judgment Day FIX 2: that second attempt must ALSO
        # clear the evidence floor, so this uses
        # `_make_two_bar_verifying_log()` (two distinct bars).
        design = _structured_design()
        generator = _FakeGenerator([_GOOD_SOURCE, _GOOD_SOURCE])
        compiler = _FakeCompiler([True, True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5), SmokeReport(passed=True, trades=5)])
        malformed_log = f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL"  # no payload -- malformed shape
        verifying_log = _make_two_bar_verifying_log(conditions={"fast_ma": 1.2345}, signal="long")
        diagnostic = _FakeDiagnostic([malformed_log, verifying_log])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=diagnostic,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=5,
            max_semantic_repairs=5,
        )

        result = run_generation_loop(
            design,
            "cand-semantic-parse-error",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATED
        assert result.repairs[GenerationStage.SEMANTIC] == 1
        assert generator.received_feedback[1][0].stage is GenerationStage.SEMANTIC


class TestDiagnosticLogForensics:
    """Task 7.5 -- `diagnostic_log.txt` is written under `project_dir`
    on both a repair attempt and the final successful attempt whenever
    parseable evidence was reached; absent when the attempt never got
    past a `DiagnosticParseError`."""

    def test_diagnostic_log_written_on_repair_and_success(self, tmp_path: Path) -> None:
        design = _structured_design()
        generator = _FakeGenerator([_GOOD_SOURCE, _GOOD_SOURCE])
        compiler = _FakeCompiler([True, True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5), SmokeReport(passed=True, trades=5)])
        refuting_log = _make_signal_eval_line(conditions={"fast_ma": 1.2345}, signal="short")
        # Fix round 1, Judgment Day FIX 2: the final, successful attempt
        # must ALSO clear the evidence floor, so this uses
        # `_make_two_bar_verifying_log()` (two distinct bars) rather than
        # a single-bar `_make_signal_eval_line()` call.
        verifying_log = _make_two_bar_verifying_log(conditions={"fast_ma": 1.2345}, signal="long")
        diagnostic = _FakeDiagnostic([refuting_log, verifying_log])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=diagnostic,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=5,
            max_semantic_repairs=5,
        )

        result = run_generation_loop(
            design,
            "cand-semantic-forensics",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATED
        diagnostic_log_path = result.project_dir / "diagnostic_log.txt"
        assert diagnostic_log_path.is_file()
        assert diagnostic_log_path.read_text(encoding="utf-8") == verifying_log

    def test_diagnostic_log_absent_when_every_attempt_parse_errors(self, tmp_path: Path) -> None:
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        malformed_log = f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL"
        diagnostic = _FakeDiagnostic([malformed_log])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=diagnostic,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=5,
            max_semantic_repairs=0,
        )

        result = run_generation_loop(
            _design(),
            "cand-semantic-parse-error-only",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        assert result.failed_stage is GenerationStage.SEMANTIC
        assert not (result.project_dir / "diagnostic_log.txt").exists()


class TestTraceabilityReusesStaticReport:
    """Task 7.6 -- on the SUCCESS path, `build_traceability_entries()`
    is called with the SAME `static_report` object computed earlier in
    that attempt's STATIC stage (no `run_static_checks()` re-run)."""

    def test_static_checks_not_rerun_for_traceability(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import rtb.flow.generation as generation_module

        call_count = {"n": 0}
        original_run_static_checks = generation_module.run_static_checks

        def _counting_run_static_checks(
            source: str, design: StrategyDesign, **kwargs: object
        ) -> object:
            call_count["n"] += 1
            return original_run_static_checks(source, design, **kwargs)

        monkeypatch.setattr(generation_module, "run_static_checks", _counting_run_static_checks)

        # Audit finding F8 (Judgment Day round 2): `_design()`'s prose-
        # only acceptance example now no longer reaches GENERATED (it
        # evaluates to `NOT_APPLICABLE`, which is repair-worthy) -- a
        # structured design whose diagnostic log VERIFIES on the first
        # attempt is needed so `call_count["n"] == 1` still proves what
        # this test is actually about (a single-attempt success calls
        # `run_static_checks()` exactly once). Fix round 1, Judgment Day
        # FIX 2: that single attempt must ALSO clear the evidence floor,
        # so this uses `_make_two_bar_verifying_log()`.
        design = _structured_design()
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        diagnostic = _FakeDiagnostic(
            [_make_two_bar_verifying_log(conditions={"fast_ma": 1.2345}, signal="long")]
        )
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=diagnostic,
        )

        result = run_generation_loop(
            design,
            "cand-semantic-static-reuse",
            deps,
            _GENEROUS_LIMITS,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATED
        assert call_count["n"] == 1


class TestLexicalProjectRootSymlink:
    def test_scaffold_refuses_in_tree_project_symlink(self, tmp_path: Path) -> None:
        workspace = tmp_path / "workspace"
        target = workspace / "real-link-project-01"
        target.mkdir(parents=True)
        link = workspace / "link-project-01"
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError as exc:
            pytest.skip(f"symlink unavailable: {exc}")
        with pytest.raises(ProjectLayoutError):
            scaffold_project(
                _design(),
                "link-project-01",
                workspace_root=workspace,
                kernel_root=DEFAULT_KERNEL_ROOT,
            )
        assert not (target / "Experts").exists()


class TestSymlinkedWorkspaceRootRejected:
    """C3 (design.md ledger, cross-agent Judgment Day round 1) -- the
    `workspace_root`-level case specifically: `reject_symlinked_design_
    root()` alone only ever inspects the LEAF `workspace_root/
    candidate_id` -- `workspace_root` ITSELF being a symlink/junction was
    never checked, so a junction'd `workspace_root` gave a normal-looking
    `candidate_id` an arbitrary-write-and-delete primitive with no error
    signal. D4 closes this via the shared `rtb.flow.workspace_paths.
    _check_no_symlink_ancestor()` ancestor walk, which (for a
    single-segment `candidate_id`) reduces to checking `base`
    (`workspace_root`) itself.

    This is DELIBERATELY NOT the same case as
    `TestJunctionBelowProjectDirRejected` below (parent-verification
    follow-up): `base=workspace_root_path`/`target=project_dir` has ZERO
    intermediate path components to walk (`candidate_id` is one path
    segment), so THIS guard can only ever catch a link ON `workspace_
    root`/`project_dir` -- never a junction planted BELOW `project_dir`,
    on `Experts`/`Include`, which is the actually-reported C3 attack
    surface. Both cases are real and both are now guarded, by two
    SEPARATE `_check_no_symlink_ancestor()` calls with different
    `base`/`target` pairs."""

    def test_scaffold_refuses_a_symlinked_workspace_root(self, tmp_path: Path) -> None:
        real_target = tmp_path / "outside-workspace-root"
        real_target.mkdir()
        workspace_root = tmp_path / "generation"
        try:
            workspace_root.symlink_to(real_target, target_is_directory=True)
        except OSError as exc:
            pytest.skip(f"symlink unavailable: {exc}")

        with pytest.raises(ProjectLayoutError):
            scaffold_project(
                _design(),
                "cand-c3-workspace-root",
                workspace_root=workspace_root,
                kernel_root=_KERNEL_ROOT,
            )

        # Nothing was ever written through the symlinked workspace_root
        # into the real, outside-the-nominal-tree target.
        assert not (real_target / "cand-c3-workspace-root").exists()


class TestJunctionBelowProjectDirRejected:
    """C3 (design.md ledger, cross-agent Judgment Day round 1,
    parent-verification follow-up): the reported defect is a junction
    BELOW `project_dir` -- at `<candidate>/Experts` or `<candidate>/
    Include` -- on the directories `scaffold_project()`/
    `run_generation_loop()` actually write into and delete from. The
    five audited kernel files (and, in the loop, `Experts/<strategy_id>.
    {mq5,ex5}`) were still reachable/writable/deletable THROUGH such a
    junction with no error at all before this fix. Deliberately NOT
    skipped on non-Windows-junction-capable platforms only -- junctions
    are a genuinely Windows-only construct (this project's actual
    deployment platform) and need no elevated privilege to create here,
    mirroring `test_flow_authoring.py::TestWriteSandboxRedMatrix.
    test_junction_ancestor_raises_before_any_write`'s own discipline."""

    def _mklink_junction(self, junction_path: Path, target_dir: Path) -> None:
        completed = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junction_path), str(target_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            pytest.skip(f"junction creation unavailable: {completed.stderr or completed.stdout}")

    def test_workspace_claim_refuses_a_junctioned_workspace_root_before_writing(
        self, tmp_path: Path
    ) -> None:
        if os.name != "nt":
            pytest.skip("directory junctions are a Windows-only construct")

        outside_dir = tmp_path / "outside-workspace-claim"
        outside_dir.mkdir()
        workspace_root = tmp_path / "generation"
        self._mklink_junction(workspace_root, outside_dir)

        with pytest.raises(ProjectLayoutError, match="symlinked base"):
            scaffold_project(
                _design(),
                "candidate-claim-root",
                workspace_root=workspace_root,
                kernel_root=_KERNEL_ROOT,
                workspace_id="design-claim-root",
            )

        assert list(outside_dir.iterdir()) == []

    def test_workspace_claim_refuses_a_junctioned_lock_root_before_truncating(
        self, tmp_path: Path
    ) -> None:
        if os.name != "nt":
            pytest.skip("directory junctions are a Windows-only construct")

        workspace_root = tmp_path / "generation"
        workspace_root.mkdir()
        outside_dir = tmp_path / "outside-lock-claim"
        outside_dir.mkdir()
        victim = outside_dir / "design-lock-root.claim"
        victim.write_bytes(b"VICTIM MUST NOT BE TRUNCATED")
        self._mklink_junction(workspace_root / ".rtb-generation-locks", outside_dir)

        with pytest.raises(ProjectLayoutError, match="symlink ancestor"):
            scaffold_project(
                _design(),
                "candidate-lock-root",
                workspace_root=workspace_root,
                kernel_root=_KERNEL_ROOT,
                workspace_id="design-lock-root",
            )

        assert victim.read_bytes() == b"VICTIM MUST NOT BE TRUNCATED"

    def test_scaffold_refuses_a_junction_at_experts(self, tmp_path: Path) -> None:
        if os.name != "nt":
            pytest.skip("directory junctions are a Windows-only construct")

        workspace_root = tmp_path / "generation"
        workspace_root.mkdir()
        project_dir = workspace_root / "cand-c3-experts-junction"
        project_dir.mkdir()
        outside_dir = tmp_path / "outside-experts-target"
        outside_dir.mkdir()
        self._mklink_junction(project_dir / "Experts", outside_dir)

        with pytest.raises(ProjectLayoutError):
            scaffold_project(
                _design(),
                "cand-c3-experts-junction",
                workspace_root=workspace_root,
                kernel_root=_KERNEL_ROOT,
            )

        # Nothing was ever written through the junction into the real,
        # outside-the-nominal-tree target.
        assert list(outside_dir.iterdir()) == []

    def test_scaffold_refuses_a_junction_at_include(self, tmp_path: Path) -> None:
        if os.name != "nt":
            pytest.skip("directory junctions are a Windows-only construct")

        workspace_root = tmp_path / "generation"
        workspace_root.mkdir()
        project_dir = workspace_root / "cand-c3-include-junction"
        project_dir.mkdir()
        outside_dir = tmp_path / "outside-include-target"
        outside_dir.mkdir()
        self._mklink_junction(project_dir / "Include", outside_dir)

        with pytest.raises(ProjectLayoutError):
            scaffold_project(
                _design(),
                "cand-c3-include-junction",
                workspace_root=workspace_root,
                kernel_root=_KERNEL_ROOT,
            )

        # None of the five audited kernel files ever landed under the
        # junction's real target -- not even inside a `RTB/` subdirectory
        # the (refused) copy would otherwise have created there.
        assert not any(outside_dir.rglob("*.mqh"))
        for kernel_filename in (
            "StrategyContext.mqh",
            "PositionOwnership.mqh",
            "RiskSizing.mqh",
            "TradeManagement.mqh",
            "SignalLogger.mqh",
        ):
            assert not (outside_dir / "RTB" / kernel_filename).exists()

    def test_loop_reaches_generation_failed_without_deleting_victim_through_experts_junction(
        self, tmp_path: Path
    ) -> None:
        """The arbitrary-DELETE half of the defect: a junction introduced
        AFTER `scaffold_project()` already ran cleanly (so scaffold's own
        guard above never saw it -- e.g. a TOCTOU race, or something else
        touching this same workspace between attempts) must never let
        `_fail()`'s "clean up any ghost `.ex5`" step delete a file
        OUTSIDE `workspace_root`, while the loop still reaches a normal
        `GENERATION_FAILED` -- the tampering must not ALSO take down the
        whole loop, only the delete it would have caused."""
        if os.name != "nt":
            pytest.skip("directory junctions are a Windows-only construct")

        design = _design()
        workspace_root = tmp_path / "generation"
        outside_dir = tmp_path / "outside-experts-loop-target"
        outside_dir.mkdir()
        victim_path = outside_dir / f"{design.strategy_id}.ex5"
        victim_path.write_bytes(b"VICTIM FILE MUST SURVIVE")

        mklink = self._mklink_junction

        class _JunctionInjectingGenerator:
            """Fakes `GenerationDeps.generate_mq5_fn`: on its FIRST call,
            AFTER `run_generation_loop()`'s own internal `scaffold_
            project()` call has already completed successfully (so
            `Experts` is still a normal directory at that point), removes
            the real (empty) `Experts` directory and replaces it with a
            junction to `outside_dir` -- simulating tampering introduced
            mid-run, between attempts. Every call returns structurally
            bad source, so the loop never reaches `mq5_path.write_bytes`/
            `compile_fn` at all -- isolating this test to `_fail()`'s own
            unlink path, the ONLY place the injected junction matters
            here."""

            def __init__(self, experts_dir: Path) -> None:
                self._experts_dir = experts_dir
                self._junctioned = False

            def __call__(self, design: StrategyDesign, feedback: tuple) -> str:
                if not self._junctioned:
                    shutil.rmtree(self._experts_dir)
                    mklink(self._experts_dir, outside_dir)
                    self._junctioned = True
                return _STRUCTURAL_BAD_SOURCE

        # Scaffold FIRST, normally -- `Experts` is a real directory when
        # `run_generation_loop()`'s own internal re-scaffold runs.
        project_dir = scaffold_project(
            design, "cand-c3-loop-victim", workspace_root=workspace_root, kernel_root=_KERNEL_ROOT
        )
        generator = _JunctionInjectingGenerator(project_dir / "Experts")
        compiler = _FakeCompiler([True])  # never reached -- structural fails every attempt
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )
        limits = GenerationLimits(
            max_code_attempts=3,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=5,
            max_semantic_repairs=5,
        )

        result = run_generation_loop(
            design,
            "cand-c3-loop-victim",
            deps,
            limits,
            workspace_root=workspace_root,
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        assert result.failed_stage is GenerationStage.STRUCTURAL
        assert victim_path.is_file()
        assert victim_path.read_bytes() == b"VICTIM FILE MUST SURVIVE"

    def test_required_layout_paths_refuse_a_junctioned_experts(self, tmp_path: Path) -> None:
        """The extracted guard still refuses a junction, standing on its own.

        `_require_safe_layout_paths()` is what both the scaffold and (next
        unit) resume validation call, so it has to refuse -- and refuse
        BEFORE anything reachable through the junction is deleted --
        regardless of which caller reaches it.
        """
        if os.name != "nt":
            pytest.skip("directory junctions are a Windows-only construct")

        design = _structured_design()
        project_dir = tmp_path / "generation" / "design-layout-guard"
        outside_dir = tmp_path / "outside-layout-guard"
        outside_dir.mkdir(parents=True)
        project_dir.mkdir(parents=True)
        self._mklink_junction(project_dir / "Experts", outside_dir)
        victim = outside_dir / "victim.mq5"
        victim.write_bytes(b"VICTIM FILE MUST SURVIVE")

        with pytest.raises(ProjectLayoutError):
            generation_module._require_safe_layout_paths(project_dir, design)

        assert victim.read_bytes() == b"VICTIM FILE MUST SURVIVE"

    def test_certified_resume_still_refuses_a_junctioned_experts(self, tmp_path: Path) -> None:
        """JD-001 (round 1) must not move the authority lookup ahead of
        the path guards: a resume whose `Experts` is a junction is refused
        exactly like a fresh scaffold, and nothing reachable through it is
        deleted."""

        if os.name != "nt":
            pytest.skip("directory junctions are a Windows-only construct")

        design = _structured_design()
        conn = _authority_conn(tmp_path, design)
        workspace_root = tmp_path / "generation"
        project_dir = workspace_root / _AUTHORITY_DESIGN_ID
        outside_dir = tmp_path / "outside-experts-resume"
        outside_dir.mkdir(parents=True)
        project_dir.mkdir(parents=True)
        self._mklink_junction(project_dir / "Experts", outside_dir)
        victim = outside_dir / "victim.mq5"
        victim.write_bytes(b"VICTIM FILE MUST SURVIVE")
        ex5_path = outside_dir / f"{design.strategy_id}.ex5"
        ex5_path.write_bytes(_CERTIFIED_EX5)
        attempt_id = _persist_attempt(conn, design, ex5_path=ex5_path, state="SUCCEEDED")
        deps, _generator, compiler = _authority_deps(conn)

        with pytest.raises(ProjectLayoutError):
            _run_authority_loop(design, deps, workspace_root)

        assert victim.read_bytes() == b"VICTIM FILE MUST SURVIVE"
        assert ex5_path.read_bytes() == _CERTIFIED_EX5
        assert compiler.calls == []
        assert _attempt_rows(conn) == [(attempt_id, 1, "SUCCEEDED")]


class TestReservedWindowsDeviceNameRejected:
    """D6 (design.md ledger): a Windows reserved device name (`con`,
    `nul`, `com1`, ...) satisfies `_CANDIDATE_ID_PATTERN` (3-64 lowercase
    alnum/`_`/`-` characters) but crashes `Path.mkdir()` with a raw,
    untyped `NotADirectoryError` instead of this module's own documented
    `ProjectLayoutError`."""

    @pytest.mark.parametrize("candidate_id", ["con", "nul", "aux", "prn", "com1", "lpt9"])
    def test_scaffold_refuses_reserved_device_name(
        self, tmp_path: Path, candidate_id: str
    ) -> None:
        assert _CANDIDATE_ID_PATTERN_FOR_TEST.fullmatch(candidate_id), (
            "fixture assumption: the reserved name must shape-pass the ordinary "
            "candidate_id pattern for this to be a genuine regression test"
        )
        with pytest.raises(ProjectLayoutError):
            scaffold_project(
                _design(),
                candidate_id,
                workspace_root=tmp_path / "generation",
                kernel_root=_KERNEL_ROOT,
            )


class TestKernelReVerifiedBeforeGeneratedSuccess:
    """M2b (design.md ledger): the ONLY kernel re-verification an attempt
    used to run happened BEFORE `compile_fn()`; nothing re-checked the
    kernel copy again before writing the `GENERATED` manifest. A kernel
    file mutated (e.g. by something else touching the same workspace)
    between that first check and the final manifest write could freeze a
    `kernel_hashes` value matching no file actually left in the
    workspace, with no error at all."""

    def test_kernel_tampered_after_compile_raises_before_generated_manifest(
        self, tmp_path: Path
    ) -> None:
        design = _structured_design()

        def _tampering_diagnostic_fn(ex5_path: Path) -> str:
            # Simulates the kernel copy being mutated AFTER `compile_fn`
            # already ran (the only pre-existing re-verify point) but
            # BEFORE this attempt would otherwise reach the GENERATED
            # manifest write. Fix round 1, Judgment Day FIX 2: this
            # attempt must ALSO clear the evidence floor to reach the
            # kernel re-verify point this test exercises, so this uses
            # `_make_two_bar_verifying_log()` (two distinct bars) rather
            # than a single-bar `_make_signal_eval_line()` call, which
            # would now repair instead of proceeding this far.
            project_dir = ex5_path.parent.parent
            tampered_path = project_dir / "Include" / "RTB" / "RiskSizing.mqh"
            tampered_path.write_bytes(tampered_path.read_bytes() + b"\n// tampered post-compile\n")
            return _make_two_bar_verifying_log(conditions={"fast_ma": 1.2345}, signal="long")

        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_tampering_diagnostic_fn,
        )

        with pytest.raises(KernelIntegrityError):
            run_generation_loop(
                design,
                "cand-m2b-post-compile-tamper",
                deps,
                _GENEROUS_LIMITS,
                workspace_root=tmp_path / "generation",
                kernel_root=_KERNEL_ROOT,
            )


class TestStaleSemanticEvidencePurgedOnRescaffold:
    """M2c (design.md ledger): `traceability.json`/`diagnostic_log.txt`
    are SEMANTIC-stage evidence written only on a successful/repaired
    SEMANTIC attempt -- left on disk across a re-scaffold, either file
    could survive alongside a workspace that subsequently re-scaffolds
    for a different attempt sequence and never reaches SEMANTIC again,
    still asserting stale `VERIFIED` evidence that no longer corresponds
    to anything actually re-checked."""

    def test_rescaffold_purges_stale_traceability_and_diagnostic_log(
        self, tmp_path: Path
    ) -> None:
        design = _design()
        workspace_root = tmp_path / "generation"

        project_dir = scaffold_project(
            design,
            "cand-m2c-stale-evidence",
            workspace_root=workspace_root,
            kernel_root=_KERNEL_ROOT,
        )
        stale_traceability = project_dir / "traceability.json"
        stale_diagnostic_log = project_dir / "diagnostic_log.txt"
        stale_traceability.write_text('[{"stale": true}]', encoding="utf-8")
        stale_diagnostic_log.write_text("stale diagnostic evidence\n", encoding="utf-8")
        assert stale_traceability.is_file()
        assert stale_diagnostic_log.is_file()

        rescaffolded_dir = scaffold_project(
            design,
            "cand-m2c-stale-evidence",
            workspace_root=workspace_root,
            kernel_root=_KERNEL_ROOT,
        )

        assert rescaffolded_dir == project_dir
        assert not stale_traceability.exists()
        assert not stale_diagnostic_log.exists()


class TestStaleExpertsArtifactsPurgedAcrossStrategyIds:
    """W3 (design.md ledger): the task-9 stale-artifact purge keyed only
    on `design.strategy_id` -- the CURRENT invocation's own design. A
    `.mq5`/`.ex5` pair left behind under `Experts/` for a DIFFERENT
    strategy_id (e.g. this `candidate_id` was previously scaffolded/run
    against an earlier design revision with a different `strategy_id`)
    was never touched by a re-scaffold, so it survives silently in a
    workspace that has since moved on to a different design."""

    def test_rescaffold_removes_orphaned_artifacts_from_a_different_strategy_id(
        self, tmp_path: Path
    ) -> None:
        design_a = _design()
        assert design_a.strategy_id == "flow-slice2-fixture"
        workspace_root = tmp_path / "generation"

        project_dir = scaffold_project(
            design_a, "cand-w3-orphan", workspace_root=workspace_root, kernel_root=_KERNEL_ROOT
        )
        experts_dir = project_dir / "Experts"
        orphan_mq5 = experts_dir / "some-other-strategy-id.mq5"
        orphan_ex5 = experts_dir / "some-other-strategy-id.ex5"
        orphan_mq5.write_text("// orphaned source from a prior strategy_id\n", encoding="utf-8")
        orphan_ex5.write_bytes(b"orphaned-compiled-bytes")
        assert orphan_mq5.is_file()
        assert orphan_ex5.is_file()

        design_b = _structured_design()
        assert design_b.strategy_id != design_a.strategy_id
        rescaffolded_dir = scaffold_project(
            design_b, "cand-w3-orphan", workspace_root=workspace_root, kernel_root=_KERNEL_ROOT
        )

        assert rescaffolded_dir == project_dir
        assert not orphan_mq5.exists()
        assert not orphan_ex5.exists()


class TestGeneratedSourceWrittenByteExact:
    """D5/M3 (design.md ledger): `generation.py`'s `write_text()` calls
    inherited Python's universal-newline TRANSLATION on write, so the
    bytes actually written to disk (and therefore handed to MetaEditor)
    differed from the bytes `run_static_checks()` had just analysed in
    memory, and a source already carrying CRLF line endings was written
    with every `\\r` doubled. Fixed by writing raw UTF-8 bytes via
    `write_bytes()`, matching `rtb.flow.authoring.write_project_file`'s
    own established discipline."""

    def test_crlf_source_is_written_without_doubling(self, tmp_path: Path) -> None:
        design = _structured_design()
        crlf_source = _GOOD_SOURCE.replace("\n", "\r\n")
        assert "\r\n" in crlf_source

        generator = _FakeGenerator([crlf_source])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        # Fix round 1, Judgment Day FIX 2: reaching `GENERATED` here also
        # requires clearing the evidence floor.
        diagnostic = _FakeDiagnostic(
            [_make_two_bar_verifying_log(conditions={"fast_ma": 1.2345}, signal="long")]
        )
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=diagnostic,
        )

        result = run_generation_loop(
            design,
            "cand-m3-crlf-source",
            deps,
            _GENEROUS_LIMITS,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATED
        mq5_path = result.project_dir / "Experts" / f"{design.strategy_id}.mq5"
        # Byte-exact: no `\r` was ever doubled, and the on-disk bytes are
        # EXACTLY what `run_static_checks()` analysed in memory -- not a
        # platform-dependent re-translation of it.
        assert mq5_path.read_bytes() == crlf_source.encode("utf-8")

    def test_diagnostic_log_is_written_byte_exact(self, tmp_path: Path) -> None:
        design = _design()
        crlf_log = _DEFAULT_DIAGNOSTIC_LOG + "\r\n// trailing CRLF-carrying comment-like content"

        def _crlf_diagnostic_fn(ex5_path: Path) -> str:
            return crlf_log

        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_crlf_diagnostic_fn,
        )
        # `_design()`'s prose-only acceptance example always evaluates to
        # NOT_APPLICABLE, which still reaches the `diagnostic_log.txt`
        # write (it happens before the outcome-gating branch) -- no need
        # for a structured/VERIFIED design just to prove this byte-exact
        # write.
        limits = GenerationLimits(
            max_code_attempts=1,
            max_compile_repairs=0,
            max_static_repairs=0,
            max_smoke_repairs=0,
            max_semantic_repairs=0,
        )

        result = run_generation_loop(
            design,
            "cand-m3-crlf-diagnostic-log",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        log_path = result.project_dir / "diagnostic_log.txt"
        assert log_path.read_bytes() == crlf_log.encode("utf-8")


class TestAbortedManifestOnEscapingException:
    """C2 (design.md ledger, cross-agent Judgment Day round 1): `_fail()`
    used to be the ONLY path that unlinked a ghost `.ex5` and wrote a
    terminal manifest -- reachable ONLY on repair-budget exhaustion.
    Every OTHER exception exit (the documented `CompileLaunchError`
    re-raise, a `KernelIntegrityError`, an infrastructure exception from
    `smoke_fn`/`diagnostic_backtest_fn`, or an adapter-raised
    `shutil.Error`/`GenerationConfigError`/`FileExistsError`) bypassed it
    entirely, leaving a CONSUMABLE `.ex5` next to a manifest still
    reading `"scaffolded"`."""

    def test_infrastructure_exception_from_smoke_fn_quarantines_the_workspace(
        self, tmp_path: Path
    ) -> None:
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])

        def _exploding_smoke_fn(ex5_path: Path) -> SmokeReport:
            raise RuntimeError("infrastructure fault unrelated to the candidate itself")

        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=_exploding_smoke_fn,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )

        with pytest.raises(RuntimeError):
            run_generation_loop(
                _design(),
                "cand-c2-smoke-infra-fault",
                deps,
                _GENEROUS_LIMITS,
                workspace_root=tmp_path / "generation",
                kernel_root=_KERNEL_ROOT,
            )

        project_dir = tmp_path / "generation" / "cand-c2-smoke-infra-fault"
        manifest = json.loads((project_dir / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["status"] == "aborted"
        assert manifest["error_type"] == "RuntimeError"
        assert "infrastructure fault" in manifest["error_message"]
        ex5_path = project_dir / "Experts" / "flow-slice2-fixture.ex5"
        assert not ex5_path.exists()

    def test_compile_launch_error_also_quarantines_the_workspace(self, tmp_path: Path) -> None:
        """Control: the ALREADY-documented `CompileLaunchError` re-raise
        used to be exactly the kind of exit C2 closes -- re-raised
        unchanged (task/design contract preserved), but now ALSO
        quarantines the workspace on its way out."""
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([CompileLaunchError("MetaEditor never produced a log")])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )

        with pytest.raises(CompileLaunchError):
            run_generation_loop(
                _design(),
                "cand-c2-compile-launch-error",
                deps,
                _GENEROUS_LIMITS,
                workspace_root=tmp_path / "generation",
                kernel_root=_KERNEL_ROOT,
            )

        project_dir = tmp_path / "generation" / "cand-c2-compile-launch-error"
        manifest = json.loads((project_dir / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["status"] == "aborted"
        assert manifest["error_type"] == "CompileLaunchError"


class TestFeedbackThreadsFullHistoryAcrossStages:
    """W4 (design.md ledger): `feedback` used to carry only the LAST
    stage's own `StageFeedback`, contradicting `GenerateMq5Fn`'s own
    documented `tuple[StageFeedback, ...]` contract -- a generator
    repairing its third mistake in a row only ever saw the MOST RECENT
    one, with no way to notice it was re-introducing a defect an earlier
    attempt's feedback already named."""

    def test_third_attempt_receives_both_prior_stage_feedbacks(self, tmp_path: Path) -> None:
        generator = _FakeGenerator([_GOOD_SOURCE, _STATIC_BAD_SOURCE, _GOOD_SOURCE])
        compiler = _FakeCompiler([CompileError("first attempt fails"), True, True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )

        run_generation_loop(
            _design(),
            "cand-w4-full-history",
            deps,
            _GENEROUS_LIMITS,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        # By the time the THIRD `generate_mq5_fn` call happens, TWO
        # different stages have already failed-and-been-repaired (COMPILE
        # on attempt 1, STATIC on attempt 2) -- the fed-back history must
        # carry BOTH, not just the most recent one.
        third_call_feedback = generator.received_feedback[2]
        assert len(third_call_feedback) == 2
        assert third_call_feedback[0].stage is GenerationStage.COMPILE
        assert third_call_feedback[1].stage is GenerationStage.STATIC


class TestKernelHashesReReadEveryIteration:
    """W5 (design.md ledger): `kernel_hashes`/`kernel_version` used to be
    computed ONCE before the loop started -- a `kernel_root` revised MID-
    LOOP (a kernel version bump landing between two attempts of the SAME
    run) went undetected even though the design's own "Loop State
    Machine" section already promises every iteration re-verifies
    against the kernel."""

    def test_kernel_revision_between_attempts_is_detected_on_the_next_one(
        self, tmp_path: Path
    ) -> None:
        mutable_kernel_root = tmp_path / "mutable-kernel"
        mutable_kernel_root.mkdir()
        for filename in (
            "StrategyContext.mqh",
            "PositionOwnership.mqh",
            "RiskSizing.mqh",
            "TradeManagement.mqh",
            "SignalLogger.mqh",
        ):
            (mutable_kernel_root / filename).write_bytes((_KERNEL_ROOT / filename).read_bytes())

        class _TamperingCompiler:
            """Fails the FIRST compile attempt (forcing a second
            iteration), and as a side effect of that first call, revises
            `mutable_kernel_root` -- simulating a kernel bump landing
            between two attempts of the SAME run."""

            def __init__(self) -> None:
                self.calls = 0

            def __call__(self, mq5_path: Path) -> Path:
                self.calls += 1
                if self.calls == 1:
                    revised = mutable_kernel_root / "RiskSizing.mqh"
                    revised.write_bytes(revised.read_bytes() + b"\n// revised mid-loop (W5)\n")
                    raise CompileError("first attempt fails, deliberately")
                ex5_path = mq5_path.with_suffix(".ex5")
                ex5_path.write_bytes(b"fake-compiled-ex5-bytes")
                return ex5_path

        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _TamperingCompiler()
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )
        limits = GenerationLimits(
            max_code_attempts=5,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=5,
            max_semantic_repairs=5,
        )

        # Attempt 2's OWN scaffolded `Include/RTB/RiskSizing.mqh` copy is
        # still the ORIGINAL bytes (nothing re-scaffolded it) -- if
        # `kernel_hashes` is re-read fresh every iteration (W5 fix), the
        # freshly-read hash for the just-revised `RiskSizing.mqh` no
        # longer matches that unchanged workspace copy, and
        # `_verify_kernel_integrity()` raises. Before the fix,
        # `kernel_hashes` stayed pinned to what `kernel_root` looked like
        # BEFORE the revision, so this mismatch was invisible and the
        # loop would proceed to attempt 2's `compile_fn()` call normally.
        with pytest.raises(KernelIntegrityError):
            run_generation_loop(
                _design(),
                "cand-w5-kernel-revision",
                deps,
                limits,
                workspace_root=tmp_path / "generation",
                kernel_root=mutable_kernel_root,
            )


class TestAbortCatchesEveryEscapingException:
    """#1 (round 3, cross-agent Judgment Day, parent-verification
    follow-up): the C2 wrapper caught `Exception`, not `BaseException` --
    a `KeyboardInterrupt` (Ctrl+C during a real multi-minute backtest,
    the most likely way a real run genuinely ends early) bypassed
    `_abort()` entirely, leaving the exact ghost-`.ex5` +
    `manifest.status="scaffolded"` shape C2 exists to close."""

    def test_keyboard_interrupt_during_smoke_still_quarantines_the_workspace(
        self, tmp_path: Path
    ) -> None:
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])  # leaves a real `.ex5` in the workspace

        def _interrupting_smoke_fn(ex5_path: Path) -> SmokeReport:
            raise KeyboardInterrupt()

        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=_interrupting_smoke_fn,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )

        with pytest.raises(KeyboardInterrupt):
            run_generation_loop(
                _design(),
                "cand-r3-1-keyboard-interrupt",
                deps,
                _GENEROUS_LIMITS,
                workspace_root=tmp_path / "generation",
                kernel_root=_KERNEL_ROOT,
            )

        project_dir = tmp_path / "generation" / "cand-r3-1-keyboard-interrupt"
        manifest = json.loads((project_dir / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["status"] == "aborted"
        ex5_path = project_dir / "Experts" / "flow-slice2-fixture.ex5"
        assert not ex5_path.exists()


class TestAbortNeverReplacesTheOriginalException:
    """#2 (round 3, cross-agent Judgment Day, parent-verification
    follow-up): `_abort()` ran `_unlink_ex5_if_safe()`/`_write_manifest()`
    unguarded -- any failure of its OWN quarantine attempt REPLACED the
    exception the caller actually saw; the original survived only as
    `__context__`. `rtb.orchestrator.driver` dispatches on
    `CompileLaunchError` BY TYPE, so an infra fault masked behind e.g. a
    `PermissionError` from a failing manifest write would be
    misclassified entirely."""

    def test_manifest_write_failure_during_abort_does_not_replace_compile_launch_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        generator = _FakeGenerator([_GOOD_SOURCE])

        def _launch_failing_compile(mq5_path: Path) -> Path:
            raise CompileLaunchError("environment fault")

        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=_launch_failing_compile,
            smoke_fn=lambda ex5_path: SmokeReport(passed=True, trades=5),
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )

        real_write_manifest = generation_module._write_manifest

        def _write_manifest_fails_for_aborted(*args: object, **kwargs: object) -> None:
            if kwargs.get("status") == "aborted":
                raise PermissionError("manifest file locked (simulated)")
            return real_write_manifest(*args, **kwargs)

        monkeypatch.setattr(generation_module, "_write_manifest", _write_manifest_fails_for_aborted)

        with pytest.raises(CompileLaunchError) as excinfo:
            run_generation_loop(
                _design(),
                "cand-r3-2-abort-manifest-fails",
                deps,
                _GENEROUS_LIMITS,
                workspace_root=tmp_path / "generation",
                kernel_root=_KERNEL_ROOT,
            )
        assert isinstance(excinfo.value, CompileLaunchError)


class TestUnlinkEx5SwallowsAnyOSError:
    """#3 (round 3, cross-agent Judgment Day, parent-verification
    follow-up): `_unlink_ex5_if_safe()` only caught `ProjectLayoutError`
    -- any OTHER `OSError` (a read-only or locked `.ex5`: routine on
    Windows -- antivirus mid-scan, a lingering MetaEditor file handle, an
    inherited read-only attribute) still propagated raw. This is a
    BEST-EFFORT cleanup helper; it must never be the reason `_fail()`/
    `_abort()` themselves fail to complete."""

    def test_locked_ex5_during_an_infrastructure_fault_still_completes_the_abort(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])  # leaves a real `.ex5` in the workspace

        def _exploding_smoke_fn(ex5_path: Path) -> SmokeReport:
            raise RuntimeError("infrastructure fault unrelated to the candidate itself")

        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=_exploding_smoke_fn,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )

        real_unlink = Path.unlink

        def _locked_unlink(self: Path, *args: object, **kwargs: object) -> None:
            if self.suffix == ".ex5":
                raise PermissionError("file is locked (simulated antivirus/handle)")
            return real_unlink(self, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", _locked_unlink)

        with pytest.raises(RuntimeError):
            run_generation_loop(
                _design(),
                "cand-r3-3-locked-ex5-abort",
                deps,
                _GENEROUS_LIMITS,
                workspace_root=tmp_path / "generation",
                kernel_root=_KERNEL_ROOT,
            )

        project_dir = tmp_path / "generation" / "cand-r3-3-locked-ex5-abort"
        manifest = json.loads((project_dir / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["status"] == "aborted"


class TestLockedEx5DuringBudgetExhaustionMatchesMainBehavior:
    """#4 (round 3, cross-agent Judgment Day, parent-verification
    follow-up -- REGRESSION control): before fixing #2/#3, this branch
    was WORSE than `main` here: a locked `.ex5` during the ORDINARY
    budget-exhaustion path (`_fail()`) raised from the unlink, got caught
    by C2's `except BaseException`, re-entered `_abort()`, retried the
    SAME doomed unlink, and failed again. On `main` (no unlink-safety
    concept at all) a locked-file `OSError` from `Path.unlink()` simply
    propagated ONCE and stopped. Fixing #2 and #3 correctly restores (and
    improves on) the clean `GENERATION_FAILED` outcome."""

    def test_locked_ex5_during_static_exhaustion_still_reaches_generation_failed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        generator = _FakeGenerator([_STATIC_BAD_SOURCE])
        compiler = _FakeCompiler([True])  # leaves a real `.ex5` in the workspace
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=smoke,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=0,
            max_smoke_repairs=5,
            max_semantic_repairs=5,
        )

        real_unlink = Path.unlink

        def _locked_unlink(self: Path, *args: object, **kwargs: object) -> None:
            if self.suffix == ".ex5":
                raise PermissionError("file is locked (simulated)")
            return real_unlink(self, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", _locked_unlink)

        # No `pytest.raises` -- the whole point is that this must NOT
        # raise at all, matching `main`'s own clean outcome.
        result = run_generation_loop(
            _design(),
            "cand-r3-4-locked-budget-exhaustion",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=_KERNEL_ROOT,
        )

        assert result.kind is GenerationOutcomeKind.GENERATION_FAILED
        assert result.failed_stage is GenerationStage.STATIC
        manifest = json.loads((result.project_dir / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["status"] == "failed"
        assert manifest["feedback"]  # terminal feedback recorded, not discarded


class TestAbortedManifestCarriesEvidence:
    """#9 (round 3, cross-agent Judgment Day, parent-verification
    follow-up): `_write_manifest()` emitted `failed_stage`/`repairs`/
    `feedback` only under `if failed_stage is not None:`, and `_abort()`
    passed no `failed_stage` (aborts have no "stage" concept) -- so an
    aborted manifest carried ZERO of the evidence accumulated before the
    escaping exception, making it STRICTLY LESS useful than the failed
    manifest it exists to be distinguished from, destroying D2's own
    justification for a separate status."""

    def test_aborted_manifest_carries_repairs_and_feedback_from_before_the_fault(
        self, tmp_path: Path
    ) -> None:
        generator = _FakeGenerator([_GOOD_SOURCE, _GOOD_SOURCE])
        compiler = _FakeCompiler([True, True])

        calls = {"n": 0}

        def _smoke_repairs_once_then_faults(ex5_path: Path) -> SmokeReport:
            calls["n"] += 1
            if calls["n"] == 1:
                return SmokeReport(passed=False, trades=0, messages=("no trades produced",))
            raise RuntimeError("infrastructure fault on the second smoke attempt")

        deps = GenerationDeps(
            generate_mq5_fn=generator,
            compile_fn=compiler,
            smoke_fn=_smoke_repairs_once_then_faults,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        )
        limits = GenerationLimits(
            max_code_attempts=10,
            max_compile_repairs=5,
            max_static_repairs=5,
            max_smoke_repairs=5,
            max_semantic_repairs=5,
        )

        with pytest.raises(RuntimeError):
            run_generation_loop(
                _design(),
                "cand-r3-9-abort-evidence",
                deps,
                limits,
                workspace_root=tmp_path / "generation",
                kernel_root=_KERNEL_ROOT,
            )

        project_dir = tmp_path / "generation" / "cand-r3-9-abort-evidence"
        manifest = json.loads((project_dir / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["status"] == "aborted"
        assert manifest["attempts"] == 2
        assert "repairs" in manifest
        assert "feedback" in manifest
        assert manifest["repairs"]["smoke"] == 1
        assert len(manifest["feedback"]) == 1
        assert manifest["feedback"][0]["stage"] == "smoke"
def test_professional_instrumentation_is_deterministic_and_pre_hash_bound() -> None:
    from rtb.tester.attestation import instrument_mql_lifecycle

    source = (
        "int OnInit(){return INIT_SUCCEEDED;}\nvoid OnTick(){}\n"
        "void OnDeinit(const int reason){}\n"
    )
    first = instrument_mql_lifecycle(source, generation_input_sha256="a" * 64)
    second = instrument_mql_lifecycle(source, generation_input_sha256="a" * 64)
    assert first == second
    assert "RTBAttestationInit()" in first
    assert "RTBAttestationTick(tick)" in first
    assert "bool ok=RTBAttestationEnd();" in first
    assert "RTB_GENERATION_INPUT_SHA256=" + "a" * 64 in first


@pytest.mark.parametrize("source", [
    "void OnTick(){}",
    "int OnInit(){return 0;}\nvoid OnTick(){}\nvoid OnTick(){}\nvoid OnDeinit(const int x){}",
    "int OnInit(){return 0;}\nvoid OnTick(){RTBAttestationEnd();}\nvoid OnDeinit(const int x){}",
])
def test_professional_instrumentation_refuses_missing_duplicate_or_injected_lifecycle(
    source: str,
) -> None:
    from rtb.tester.attestation import TickAttestationError, instrument_mql_lifecycle

    with pytest.raises(TickAttestationError):
        instrument_mql_lifecycle(source, generation_input_sha256="a" * 64)


def test_professional_dependency_plan_is_source_derived_and_canonical() -> None:
    from rtb.tester.attestation import parse_mql_dependency_plan

    source = (
        "// RTB_DEPENDENCY RSI PERIOD_H1 rsi_handle 0 1 14\n"
        "// RTB_DEPENDENCY EMA PERIOD_M15 ema_handle 0 2 50\n"
    )
    probes, manifest = parse_mql_dependency_plan(source)
    assert [(item.indicator, item.timeframe, item.handle) for item in probes] == [
        ("EMA", "PERIOD_M15", "ema_handle"),
        ("RSI", "PERIOD_H1", "rsi_handle"),
    ]
    assert manifest == (("EMA", "M15", 50), ("RSI", "H1", 14))


def test_professional_dependency_plan_accepts_canonical_empty_plan() -> None:
    from rtb.tester.attestation import parse_mql_dependency_plan

    assert parse_mql_dependency_plan("void OnTick() {}") == ((), ())


@pytest.mark.parametrize(
    "source",
    [
        "// RTB_DEPENDENCY RSI PERIOD_H1 bad-handle 0 1 14",
        (
            "// RTB_DEPENDENCY RSI PERIOD_H1 rsi_handle 0 1 14\n"
            "// RTB_DEPENDENCY malformed"
        ),
    ],
)
def test_professional_dependency_plan_refuses_malformed_declaration(source: str) -> None:
    from rtb.tester.attestation import TickAttestationError, parse_mql_dependency_plan

    with pytest.raises(TickAttestationError):
        parse_mql_dependency_plan(source)


def test_professional_dependency_plan_still_refuses_duplicates() -> None:
    from rtb.tester.attestation import TickAttestationError, parse_mql_dependency_plan

    source = (
        "// RTB_DEPENDENCY RSI PERIOD_H1 first_handle 0 1 14\n"
        "// RTB_DEPENDENCY RSI PERIOD_H1 second_handle 0 1 14"
    )
    with pytest.raises(TickAttestationError, match="contains duplicates"):
        parse_mql_dependency_plan(source)


def test_professional_dependency_plan_refuses_noncausal_timeframe() -> None:
    from rtb.tester.attestation import TickAttestationError, parse_mql_dependency_plan

    source = "// RTB_DEPENDENCY RSI PERIOD_M2 handle 0 1 14"
    with pytest.raises(TickAttestationError, match="dependency plan is invalid"):
        parse_mql_dependency_plan(source)


def test_generation_input_fingerprint_tracks_candidate_design_and_kernel() -> None:
    """The canonical rule is the ONE definition of a generation input's identity.

    A resume re-derives this digest to decide whether a persisted attempt may
    be reused, so every input of the rule -- candidate, design, kernel hashes
    and kernel version -- has to move it, and identical inputs must reproduce
    it. Idempotence is asserted as well as sensitivity, because a digest that
    drifted between two identical calls could never gate anything.
    """
    design = _structured_design()
    kernel_hashes = generation_module._kernel_hashes(_KERNEL_ROOT)
    kernel_version = generation_module._read_kernel_version(_KERNEL_ROOT)
    digest = generation_module._generation_input_sha256

    base = digest(design, "cand-a", "design-a", kernel_hashes, kernel_version)
    assert base == digest(design, "cand-a", "design-a", kernel_hashes, kernel_version)
    assert base != digest(design, "cand-b", "design-a", kernel_hashes, kernel_version)
    assert base != digest(design, "cand-a", "design-b", kernel_hashes, kernel_version)
    rotated = {**kernel_hashes, sorted(kernel_hashes)[0]: "0" * 64}
    assert base != digest(design, "cand-a", "design-a", rotated, kernel_version)
    assert base != digest(design, "cand-a", "design-a", kernel_hashes, kernel_version + "-next")


# -- JD-001 (`odd/tasks/initial-authoring-corrections.md`, round 1): a
# generation RESUME must reuse the attempt's own certified artifacts. The
# defect is an ordering one -- the scaffold runs first and PURGES the
# `.mq5`/`.ex5`, the compile receipt and the semantic evidence, and only
# then does the authority lookup read the purged `.ex5` back as success
# evidence. Every attempt below is persisted through the REAL
# `GenerationAttemptRepository` write sequence, in the order production
# performs it (allocation, seed, committed code authority, success status),
# so the fixture cannot stage a state production could not reach. This unit
# covers the TERMINAL `SUCCEEDED` window; the in-flight `SEEDED` window and
# the `ALLOCATED` uncertainty stop are the next unit's (see
# `.rtb-oos-visual-check/authoring-judgment-846b2f5/implementation/U2_PENDING_TESTS.md`).
_AUTHORITY_DESIGN_ID = "design-generation-authority"
_AUTHORITY_CANDIDATE = "cand-generation-authority"
_AUTHORITY_NOW = "2026-08-11T00:00:00Z"
_CERTIFIED_EX5 = b"certified-executable-bytes"
_CERTIFIED_TRACEABILITY = b"certified traceability evidence"
_CERTIFIED_DIAGNOSTIC_LOG = b"certified diagnostic log evidence"
_INSTRUMENTED_SOURCE = "// instrumented source retained by its generation seed\n" + _GOOD_SOURCE
_SEEDED_SOURCE = "// RTB_DEPENDENCY SMA PERIOD_M15 g_ma_handle 0 1 10\n" + _GOOD_SOURCE
_ORPHAN_SOURCE = b"orphan source belonging to no certified attempt"
_EVIDENCE_PATTERNS = (
    "Experts/*.mq5",
    "Experts/*.ex5",
    "Include/RTB/*.mqh",
    ".rtb-verification/compile-receipt.json",
    "traceability.json",
    "diagnostic_log.txt",
)


def _authority_conn(tmp_path: Path, design: StrategyDesign) -> sqlite3.Connection:
    """A migrated database holding just the design row the authority needs."""
    conn, campaign = _runtime_database(tmp_path / "generation-authority.sqlite3")
    conn.execute(
        "INSERT INTO strategy_designs (design_id,campaign_id,design_json,created_at_utc)"
        " VALUES (?,?,?,?)",
        (_AUTHORITY_DESIGN_ID, campaign.id, design.model_dump_json(), _AUTHORITY_NOW),
    )
    return conn


def _authority_workspace(tmp_path: Path, design: StrategyDesign) -> tuple[Path, Path, Path]:
    """One certified workspace built on the REAL scaffold's kernel copies."""
    workspace_root = tmp_path / "generation"
    project_dir = scaffold_project(
        design,
        _AUTHORITY_CANDIDATE,
        workspace_root=workspace_root,
        kernel_root=_KERNEL_ROOT,
        workspace_id=_AUTHORITY_DESIGN_ID,
    )
    experts = project_dir / "Experts"
    (experts / f"{design.strategy_id}.mq5").write_bytes(_INSTRUMENTED_SOURCE.encode())
    ex5_path = experts / f"{design.strategy_id}.ex5"
    ex5_path.write_bytes(_CERTIFIED_EX5)
    (project_dir / "traceability.json").write_bytes(_CERTIFIED_TRACEABILITY)
    (project_dir / "diagnostic_log.txt").write_bytes(_CERTIFIED_DIAGNOSTIC_LOG)
    return workspace_root, project_dir, ex5_path


def _persist_attempt(
    conn: sqlite3.Connection,
    design: StrategyDesign,
    *,
    ex5_path: Path,
    state: str,
    candidate_key: str = _AUTHORITY_CANDIDATE,
    code_authority: bool = True,
    fingerprint: str | None = None,
) -> str:
    """Persist one attempt in production's own write order.

    `ALLOCATED` is allocation alone; `SEEDED` adds the seed and (unless
    `code_authority` is False) the committed code authority, never a success
    status; `SUCCEEDED` finishes that sequence. An unfinished seed is seeded
    with `_SEEDED_SOURCE` -- the dependency declaration
    `run_static_checks(require_dependency_declarations=True)` demands -- so the
    continuing path is exercised without weakening that policy. The input
    fingerprint comes from production's OWN rule, never a second formula.
    """
    repository = GenerationAttemptRepository(conn)
    if fingerprint is None:
        fingerprint = generation_module._generation_input_sha256(
            design,
            candidate_key,
            _AUTHORITY_DESIGN_ID,
            generation_module._kernel_hashes(_KERNEL_ROOT),
            generation_module._read_kernel_version(_KERNEL_ROOT),
        )
    attempt = repository.allocate(
        design_id=_AUTHORITY_DESIGN_ID,
        candidate_key=candidate_key,
        generation_input_sha256=fingerprint,
        recorded_at_utc=_AUTHORITY_NOW,
    )
    seed = None
    if state in {"SEEDED", "SUCCEEDED"}:
        seed = repository.append_seed(
            attempt_id=attempt.attempt_id,
            source_text=_INSTRUMENTED_SOURCE if code_authority else _SEEDED_SOURCE,
            plan_json='{"dependencies":[]}',
            recorded_at_utc=_AUTHORITY_NOW,
        )
    if code_authority:
        assert seed is not None
        repository.append_code_authority(
            attempt_id=attempt.attempt_id,
            seed_sha256=seed.seed_sha256,
            ex5_sha256=hashlib.sha256(ex5_path.read_bytes()).hexdigest(),
            recorded_at_utc=_AUTHORITY_NOW,
        )
    if state == "SUCCEEDED":
        repository.finish_success(
            attempt_id=attempt.attempt_id, ex5_path=ex5_path, recorded_at_utc=_AUTHORITY_NOW
        )
    return attempt.attempt_id


def _authority_deps(
    conn: sqlite3.Connection,
) -> tuple[GenerationDeps, _FakeGenerator, _FakeCompiler]:
    """Authority-backed deps over verifying fakes, with call recorders."""
    generator = _FakeGenerator([_GOOD_SOURCE])
    compiler = _FakeCompiler([True])
    smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
    diagnostic = _FakeDiagnostic([_make_two_bar_verifying_log(conditions={"fast_ma": 1.2345})])
    deps = GenerationDeps(
        generate_mq5_fn=generator, compile_fn=compiler, smoke_fn=smoke,
        diagnostic_backtest_fn=diagnostic,
        authority_repository=GenerationAttemptRepository(conn),
        authority_design_id=_AUTHORITY_DESIGN_ID,
        authority_now_fn=lambda: _AUTHORITY_NOW,
    )
    return deps, generator, compiler


def _evidence_bytes(project_dir: Path) -> dict[str, bytes]:
    """Every byte a resume must leave untouched, keyed by relative path."""
    files = [path for pattern in _EVIDENCE_PATTERNS for path in sorted(project_dir.glob(pattern))]
    return {path.relative_to(project_dir).as_posix(): path.read_bytes() for path in files}


def _attempt_rows(conn: sqlite3.Connection) -> list[tuple]:
    return conn.execute(
        "SELECT attempt_id,ordinal,state FROM generation_attempts ORDER BY ordinal"
    ).fetchall()


def _run_authority_loop(
    design: StrategyDesign,
    deps: GenerationDeps,
    workspace_root: Path,
):
    return run_generation_loop(
        design,
        _AUTHORITY_CANDIDATE,
        deps,
        _GENEROUS_LIMITS,
        workspace_root=workspace_root,
        kernel_root=_KERNEL_ROOT,
        workspace_id=_AUTHORITY_DESIGN_ID,
    )


class TestGenerationAuthorityResume:
    """JD-001 round 1: certified authority is reused, never purged first."""

    def test_incomplete_certified_source_refuses_resume_without_mutation(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setitem(globals(), "_INSTRUMENTED_SOURCE", "// incomplete certified source\n")
        design = _structured_design()
        conn = _authority_conn(tmp_path, design)
        workspace_root, project_dir, ex5_path = _authority_workspace(tmp_path, design)
        _persist_attempt(conn, design, ex5_path=ex5_path, state="SUCCEEDED")
        deps, generator, compiler = _authority_deps(conn)
        evidence = _evidence_bytes(project_dir)
        rows = _attempt_rows(conn)

        with pytest.raises(GenerationConfigError, match="one complete lifecycle"):
            _run_authority_loop(design, deps, workspace_root)

        assert _evidence_bytes(project_dir) == evidence
        assert _attempt_rows(conn) == rows
        assert generator.received_feedback == []
        assert compiler.calls == []

    @pytest.mark.parametrize("state", ["SEEDED", "SUCCEEDED"])
    def test_certified_attempt_resumes_without_recompiling(
        self, tmp_path: Path, state: str
    ) -> None:
        design = _structured_design()
        conn = _authority_conn(tmp_path, design)
        workspace_root, project_dir, ex5_path = _authority_workspace(tmp_path, design)
        attempt_id = _persist_attempt(conn, design, ex5_path=ex5_path, state=state)
        deps, generator, compiler = _authority_deps(conn)
        evidence = _evidence_bytes(project_dir)

        result = _run_authority_loop(design, deps, workspace_root)

        assert result.kind is GenerationOutcomeKind.GENERATED
        assert result.ex5_path == ex5_path
        assert generator.received_feedback == []
        assert compiler.calls == []
        assert _evidence_bytes(project_dir) == evidence
        repository = GenerationAttemptRepository(conn)
        assert repository.selected(_AUTHORITY_CANDIDATE).attempt_id == attempt_id
        assert repository.code_sha256(attempt_id) == hashlib.sha256(_CERTIFIED_EX5).hexdigest()
        assert _attempt_rows(conn) == [(attempt_id, 1, "SUCCEEDED")]

        # Repeating the resume is idempotent, manifest included: the second
        # pass rewrites the same status, attempt ordinal and digest, so
        # nothing about the certified evidence moves.
        manifest = (project_dir / "manifest.json").read_bytes()
        second = _run_authority_loop(design, deps, workspace_root)

        assert second.kind is GenerationOutcomeKind.GENERATED
        assert second.ex5_path == ex5_path
        assert _evidence_bytes(project_dir) == evidence
        assert (project_dir / "manifest.json").read_bytes() == manifest
        assert generator.received_feedback == []
        assert compiler.calls == []

    @pytest.mark.parametrize("state", ["SEEDED", "SUCCEEDED"])
    @pytest.mark.parametrize(
        "fault",
        [
            "foreign_input",
            "ex5_drifted",
            "ex5_missing",
            "source_drifted",
            "source_missing",
            "kernel_drifted",
            "kernel_missing",
        ],
    )
    def test_mismatched_or_missing_certified_evidence_fails_closed(
        self, tmp_path: Path, state: str, fault: str
    ) -> None:
        design = _structured_design()
        conn = _authority_conn(tmp_path, design)
        workspace_root, project_dir, ex5_path = _authority_workspace(tmp_path, design)
        attempt_id = _persist_attempt(
            conn,
            design,
            ex5_path=ex5_path,
            state=state,
            fingerprint="f" * 64 if fault == "foreign_input" else None,
        )
        mq5_path = project_dir / "Experts" / f"{design.strategy_id}.mq5"
        kernel_copy = project_dir / "Include" / "RTB" / generation_module._KERNEL_FILENAMES[0]
        if fault == "ex5_drifted":
            ex5_path.write_bytes(b"substituted executable")
        elif fault == "ex5_missing":
            ex5_path.unlink()
        elif fault == "source_drifted":
            mq5_path.write_bytes(_INSTRUMENTED_SOURCE.encode() + b"// drifted after certification")
        elif fault == "source_missing":
            mq5_path.unlink()
        elif fault == "kernel_drifted":
            kernel_copy.write_bytes(kernel_copy.read_bytes() + b"\n// kernel drift")
        elif fault == "kernel_missing":
            kernel_copy.unlink()
        deps, generator, compiler = _authority_deps(conn)
        evidence = _evidence_bytes(project_dir)
        expected = {
            "foreign_input": GenerationError,
            "source_drifted": GenerationError,
            "source_missing": GenerationError,
            "kernel_drifted": GenerationError,
            "kernel_missing": GenerationError,
        }.get(fault, (GenerationError, ValueError))

        with pytest.raises(expected):
            _run_authority_loop(design, deps, workspace_root)

        assert _evidence_bytes(project_dir) == evidence
        assert generator.received_feedback == []
        assert compiler.calls == []
        assert _attempt_rows(conn) == [(attempt_id, 1, state)]

    @pytest.mark.parametrize("preflight", ["allocated", "unfinished_foreign_input"])
    def test_preflight_refusal_never_touches_the_workspace(
        self, tmp_path: Path, preflight: str
    ) -> None:
        """Both pre-scaffold refusals leave the workspace exactly as it was.

        `allocated` is uncertain ownership; `unfinished_foreign_input` is a
        seed whose persisted fingerprint no longer matches this design,
        candidate and kernel even though no code authority exists yet. Neither
        may purge or rewrite the workspace on its way out.
        """
        design = _structured_design()
        conn = _authority_conn(tmp_path, design)
        workspace_root, project_dir, ex5_path = _authority_workspace(tmp_path, design)
        if preflight == "allocated":
            attempt_id = _persist_attempt(
                conn, design, ex5_path=ex5_path, state="ALLOCATED", code_authority=False
            )
            expected = pytest.raises(GenerationConfigError, match="uncertain authoring ownership")
            row_state = "ALLOCATED"
        else:
            attempt_id = _persist_attempt(
                conn,
                design,
                ex5_path=ex5_path,
                state="SEEDED",
                code_authority=False,
                fingerprint="f" * 64,
            )
            expected = pytest.raises(GenerationError)
            row_state = "SEEDED"
        orphan = project_dir / "Experts" / "orphan-strategy.mq5"
        orphan.write_bytes(_ORPHAN_SOURCE)
        deps, generator, compiler = _authority_deps(conn)
        evidence = _evidence_bytes(project_dir)

        with expected:
            _run_authority_loop(design, deps, workspace_root)

        assert _evidence_bytes(project_dir) == evidence
        assert orphan.read_bytes() == _ORPHAN_SOURCE
        assert generator.received_feedback == []
        assert compiler.calls == []
        assert _attempt_rows(conn) == [(attempt_id, 1, row_state)]

    def test_unfinished_seed_replays_its_stored_source_without_a_second_codegen(
        self, tmp_path: Path
    ) -> None:
        """A seed with no code authority is not certified and has nothing to reuse.

        The ordinary path continues, replaying the STORED seed as the source
        (no second codegen, no new attempt). The source on disk is deliberately
        absent: a crash can precede its write, and demanding it would refuse a
        recovery the stored seed legitimately provides.
        """
        design = _structured_design()
        conn = _authority_conn(tmp_path, design)
        workspace_root, project_dir, ex5_path = _authority_workspace(tmp_path, design)
        mq5_path = project_dir / "Experts" / f"{design.strategy_id}.mq5"
        mq5_path.unlink()
        attempt_id = _persist_attempt(
            conn, design, ex5_path=ex5_path, state="SEEDED", code_authority=False
        )
        deps, generator, compiler = _authority_deps(conn)

        result = _run_authority_loop(design, deps, workspace_root)

        assert result.kind is GenerationOutcomeKind.GENERATED
        assert result.attempts == 1
        assert generator.received_feedback == []
        assert len(compiler.calls) == 1
        assert mq5_path.read_bytes() == _SEEDED_SOURCE.encode()
        assert _attempt_rows(conn) == [(attempt_id, 1, "SUCCEEDED")]
        assert GenerationAttemptRepository(conn).selected(_AUTHORITY_CANDIDATE).attempt_id == (
            attempt_id
        )
