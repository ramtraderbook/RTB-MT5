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

import json
import re
from pathlib import Path

import pytest

from rtb.flow.adapters import _safe_rmtree, make_real_compile_fn
from rtb.flow.deps import GenerationDeps, GenerationLimits, SmokeReport
from rtb.flow.errors import GenerationConfigError, KernelIntegrityError, ProjectLayoutError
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
from rtb.tester.errors import CompileError, CompileLaunchError
from rtb.tester.guard import approve
from tests.conftest import read_kernel_version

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
    shift: int = 1,
    signal: str = "long",
    own_count: int = 0,
    max_positions: int = 1,
    lot: float = 0.10,
    conditions: dict[str, float] | None = None,
) -> str:
    payload = (
        f"bar_time=2024.01.02 09:45:00;shift={shift};signal={signal};"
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
        # design/diagnostic pair that actually reaches `VERIFIED`.
        design = _structured_design()
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        diagnostic = _FakeDiagnostic(
            [_make_signal_eval_line(conditions={"fast_ma": 1.2345}, signal="long")]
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
        # log VERIFIES keeps the SEMANTIC stage out of the picture.
        design = _structured_design()
        generator = _FakeGenerator([_GOOD_SOURCE, _GOOD_SOURCE])
        compiler = _FakeCompiler([CompileError("first attempt fails"), True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        diagnostic = _FakeDiagnostic(
            [_make_signal_eval_line(conditions={"fast_ma": 1.2345}, signal="long")]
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
        # is terminal, so the manifest carries exactly one feedback
        # entry and a non-zero `repairs.static` count.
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
        assert len(manifest["feedback"]) == 1
        assert manifest["feedback"][0]["stage"] == "static"
        assert manifest["feedback"][0]["messages"]
        # Every STATIC repair message must LOCATE its finding. Some codes
        # name the offending text (EXTRA_INCLUDE carries the include
        # path), but others are purely positional -- LINE_CONTINUATION
        # says only that a splice exists somewhere -- so without the line
        # the generator guesses which line to repair and each wrong guess
        # costs one of `max_static_repairs`.
        assert all(
            re.search(r"^\w+ \(line \d+\): ", message)
            for message in manifest["feedback"][0]["messages"]
        )


class TestSemanticStageSuccessPath:
    """Task 7.1-7.2 -- `VERIFIED` lets the attempt proceed to `GENERATED`,
    and `traceability.json` is written well-formed on the success path.
    (Originally `VERIFIED` AND `NOT_APPLICABLE` both proceeded to
    success; audit finding F8, Judgment Day round 2, moved
    `NOT_APPLICABLE` to `TestSemanticStageNotApplicableNowGatesLikeMint`
    below -- see that class's docstring for why.)"""

    def test_verified_outcome_reaches_generated_and_writes_traceability(
        self, tmp_path: Path
    ) -> None:
        design = _structured_design()
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        diagnostic = _FakeDiagnostic([_make_signal_eval_line(conditions={"fast_ma": 1.2345})])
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
        design = _structured_design()
        generator = _FakeGenerator([_GOOD_SOURCE, _GOOD_SOURCE])
        compiler = _FakeCompiler([True, True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5), SmokeReport(passed=True, trades=5)])
        malformed_log = f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL"  # no payload -- malformed shape
        verifying_log = _make_signal_eval_line(conditions={"fast_ma": 1.2345}, signal="long")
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
        verifying_log = _make_signal_eval_line(conditions={"fast_ma": 1.2345}, signal="long")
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

        def _counting_run_static_checks(source: str, design: StrategyDesign) -> object:
            call_count["n"] += 1
            return original_run_static_checks(source, design)

        monkeypatch.setattr(generation_module, "run_static_checks", _counting_run_static_checks)

        # Audit finding F8 (Judgment Day round 2): `_design()`'s prose-
        # only acceptance example now no longer reaches GENERATED (it
        # evaluates to `NOT_APPLICABLE`, which is repair-worthy) -- a
        # structured design whose diagnostic log VERIFIES on the first
        # attempt is needed so `call_count["n"] == 1` still proves what
        # this test is actually about (a single-attempt success calls
        # `run_static_checks()` exactly once).
        design = _structured_design()
        generator = _FakeGenerator([_GOOD_SOURCE])
        compiler = _FakeCompiler([True])
        smoke = _FakeSmoke([SmokeReport(passed=True, trades=5)])
        diagnostic = _FakeDiagnostic(
            [_make_signal_eval_line(conditions={"fast_ma": 1.2345}, signal="long")]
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
