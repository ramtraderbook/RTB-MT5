"""Injectable dependency seam for the Slice 2 open-generation + bounded
repair loop (change `rtb-flow-generation-front`, Slice 2, design §
"Interfaces" / "Architecture Decisions"), extended by Slice 3 (design-
slice3.md § "Loop wiring") with a fourth external-effect seam and a
fifth repair-budget cap for the SEMANTIC stage.

Mirrors `rtb.orchestrator.models.TesterDeps`'s own fake-tester
dependency-injection pattern -- every external effect (codegen,
MetaEditor compile, smoke backtest, diagnostic-mode backtest) is a
`Callable` field threaded through `rtb.flow.generation.run_generation_
loop()`, so default pytest runs against pure fakes and the real
adapters (`rtb.flow.adapters`) are exercised only by the one gated
`@real_terminal` test.

Deliberate deviation from `TesterDeps`: `GenerationDeps` has NO real
default for any field (design decision "GenerationDeps with NO
defaults", reaffirmed by design-slice3.md's own "`GenerationDeps`/
`GenerationLimits` gain new REQUIRED fields" decision row) -- unlike
`TesterDeps.run_backtest_fn`/`compile_ea_fn`, which default to the REAL
`rtb.tester` functions, there is no real codegen function yet (Slice 4
builds it) and the real compile/smoke/diagnostic adapters each need an
`ApprovedTarget` bound at construction time, so none can ever be a
sensible zero-argument default. A caller must always supply all four
fields explicitly.

`GenerateMq5Fn` is typed loosely (`Callable[..., str]`), the same
loose-`Callable` convention `rtb.orchestrator.models.LogCandidateRunFn`
already establishes for a seam whose full signature would otherwise
require importing back from the very module (`rtb.flow.generation`)
that imports THIS module for `GenerationDeps`/`GenerationLimits` --
tightening the type here would create an import cycle.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from rtb.storage.generation_attempts import GenerationAttemptRepository

from rtb.flow.errors import GenerationConfigError

__all__ = [
    "AuthoringInputMap",
    "CompileProjectFn",
    "DiagnosticBacktestFn",
    "GenerateMq5Fn",
    "GenerationDeps",
    "GenerationLimits",
    "SmokeBacktestFn",
    "SmokeReport",
    "VerificationDiagnosticBacktestFn",
    "VerificationSmokeBacktestFn",
]

# `(design: StrategyDesign, feedback: tuple[StageFeedback, ...]) -> str`
# -- loosely typed, see module docstring.
GenerateMq5Fn = Callable[..., str]

# `mq5_path: Path -> ex5_path: Path`; raises
# `rtb.tester.errors.CompileError` / `CompileLaunchError`.
CompileProjectFn = Callable[[Path], Path]


@dataclass(frozen=True, slots=True)
class SmokeReport:
    """The result of one smoke-backtest run (design § "Interfaces",
    `SmokeBacktestFn`) -- `passed` iff the smoke backtest produced at
    least the required minimum trade count; `messages` carries
    human-readable repair feedback when it did not."""

    passed: bool
    trades: int
    messages: tuple[str, ...] = ()
    diagnostics: dict[str, object] | None = None


# `ex5_path: Path -> SmokeReport`.
SmokeBacktestFn = Callable[[Path], SmokeReport]

# `ex5_path: Path -> raw diagnostic-log text (already read; NOT a file
# path)` (change `rtb-flow-generation-front`, Slice 3, design §
# "Loop wiring"). The SEMANTIC stage runs this as a SEPARATE backtest
# from `smoke_fn`'s own run -- see design-slice3.md's own "Architecture
# Decisions" for why `SmokeReport`'s existing contract stays untouched.
DiagnosticBacktestFn = Callable[[Path], str]

# Every authoring verification run must explicitly write a tester `.set`
# map. Restrict this to registered design-controlled numeric inputs plus
# the diagnostic boolean; account and terminal settings never belong here.
AuthoringInputMap = dict[str, int | float | bool]

# The verification surface has a stronger contract than the legacy generation
# loop: callers provide the complete registered-design input map explicitly.
VerificationSmokeBacktestFn = Callable[[Path, AuthoringInputMap], SmokeReport]
VerificationDiagnosticBacktestFn = Callable[[Path, AuthoringInputMap], str]


def _require_real_int(value: object, *, field_name: str, minimum: int) -> None:
    """Fail-closed field guard mirroring `rtb.orchestrator.models.
    RetryPolicy`/`SmokeConfig.__post_init__`: rejects a `bool` (an
    `int` subclass but never a genuine count), any non-`int` (which
    also catches a NaN-shaped `float` -- an `int` can never be NaN), and
    a value below `minimum`."""
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise GenerationConfigError(
            f"GenerationLimits.{field_name} must be a real int >= {minimum}, got {value!r}"
        )


@dataclass(frozen=True, slots=True)
class GenerationLimits:
    """Every repair-loop budget, ALL required (no silent defaults --
    mirrors `SmokeConfig`'s own discipline, design § "GenerationLimits").

    `max_code_attempts` is the GLOBAL cap on `deps.generate_mq5_fn(...)`
    invocations across the whole loop (>= 1 -- a loop that may never
    even try once is nonsensical). `max_compile_repairs`/
    `max_static_repairs`/`max_smoke_repairs`/`max_semantic_repairs` are
    PER-STAGE repair caps (>= 0 -- `0` means "the first failure at that
    stage is terminal", never retried). `max_semantic_repairs` is the
    Slice 3 addition (design-slice3.md § "Loop wiring") for the
    SEMANTIC stage."""

    max_code_attempts: int
    max_compile_repairs: int
    max_static_repairs: int
    max_smoke_repairs: int
    max_semantic_repairs: int

    def __post_init__(self) -> None:
        _require_real_int(self.max_code_attempts, field_name="max_code_attempts", minimum=1)
        _require_real_int(self.max_compile_repairs, field_name="max_compile_repairs", minimum=0)
        _require_real_int(self.max_static_repairs, field_name="max_static_repairs", minimum=0)
        _require_real_int(self.max_smoke_repairs, field_name="max_smoke_repairs", minimum=0)
        _require_real_int(self.max_semantic_repairs, field_name="max_semantic_repairs", minimum=0)


@dataclass(frozen=True, slots=True)
class GenerationDeps:
    """The four injectable external effects `run_generation_loop()`
    calls -- NO defaults (design decision table "GenerationDeps with NO
    defaults", reaffirmed by design-slice3.md): a caller must always
    supply all four explicitly. Default pytest injects fakes for every
    field; the real adapters (`rtb.flow.adapters`) are constructed only
    by the one gated `@real_terminal` test. `diagnostic_backtest_fn` is
    the Slice 3 addition (design-slice3.md § "Loop wiring") for the
    SEMANTIC stage."""

    generate_mq5_fn: GenerateMq5Fn
    compile_fn: CompileProjectFn
    smoke_fn: SmokeBacktestFn
    diagnostic_backtest_fn: DiagnosticBacktestFn
    authority_repository: GenerationAttemptRepository | None = None
    authority_design_id: str | None = None
    authority_now_fn: Callable[[], str] | None = None
