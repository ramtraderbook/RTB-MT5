"""ONE genuine real-terminal end-to-end test for the Slice 2 generation
loop (change `rtb-flow-generation-front`, Slice 2, task 6.7).

Marked `@pytest.mark.real_terminal` (registered in root `pyproject.
toml`) and DESELECTED BY DEFAULT via `addopts = "-m 'not mt5live and
not real_terminal'"` -- mirrors `test_tester_e2e.py`'s own marker +
runtime `pytest.skip()` guard discipline EXACTLY: every guard in this
file degrades to a clean SKIP, never a spurious failure or a silent
no-op pass, on a machine missing a real research terminal.

## What this proves when actually run

`scaffold_project()` -> `run_generation_loop()` with
`rtb.flow.adapters.make_real_compile_fn()`/`make_real_smoke_fn()`
constructed against a REAL `research`-mode terminal from the real
project registry (`config/terminals.yaml`) -- a genuine
compile-then-smoke-backtest of a scaffolded minimal design, with a
trivial fake `generate_mq5_fn` returning one fixed, already-known-good
`.mq5` source (this change ships no real codegen -- Slice 4 does).

## Why this stays skipped by default

A `research`-mode terminal IS provisioned on this machine (`research_01`
at `C:/MT5/Research-01`, declared in `config/terminals.yaml`) -- the
skip is NOT enforced by terminal absence. It is enforced by (1) the
`real_terminal` marker being DESELECTED by default (`addopts = "-m 'not
mt5live and not real_terminal'"`, root `pyproject.toml`), and (2) even
under an explicit `-m real_terminal` selection, this file's own runtime
`RTB_FLOW_E2E_OPT_IN` gate below, which additionally requires
`RTB_FLOW_E2E_OPT_IN=1` before ever touching the terminal -- exactly
like `test_tester_e2e.py`'s own marker + runtime-gate discipline. Slice
2 was built and verified entirely via fakes (`test_flow_generation.py`);
this file additionally still guards with `pytest.skip()` at runtime
(not just the marker) for the (also legitimate) case of running this
suite on a machine that genuinely has no terminal installed, or where
`_TERMINAL_ID`/the registry entry is absent.
"""

from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path

import pytest

from rtb.flow.adapters import make_real_compile_fn, make_real_diagnostic_fn, make_real_smoke_fn
from rtb.flow.deps import GenerationDeps, GenerationLimits
from rtb.flow.generation import DEFAULT_KERNEL_ROOT, GenerationOutcomeKind, run_generation_loop
from rtb.flow.models import (
    AcceptanceExample,
    ConditionScale,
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
from rtb.registry.loader import load_registry
from rtb.tester.guard import DEFAULT_RESEARCH_PREFIX, approve

_REPO_ROOT = Path(__file__).resolve().parents[2]
_REGISTRY_PATH = _REPO_ROOT / "config" / "terminals.yaml"
_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "mql5"

_TERMINAL_ID = os.environ.get("RTB_E2E_TERMINAL_ID", "research_01")
_RESEARCH_PREFIX = os.environ.get("RTB_E2E_RESEARCH_PREFIX", DEFAULT_RESEARCH_PREFIX)

# Explicit env opt-in (mirrors `test_tester_e2e.py`'s own extra
# `RTB_E2E_MQ5_PATH` gate): even an explicit `-m real_terminal`
# selection on a machine that DOES have a provisioned, `installed=True`
# research terminal must NOT silently spawn a real compile/backtest
# unless this is also set. Registry/terminal presence alone is never
# sufficient consent to touch a real terminal.
_OPT_IN = os.environ.get("RTB_FLOW_E2E_OPT_IN") == "1"


def _minimal_design() -> StrategyDesign:
    return StrategyDesign(
        # `schema_version=2` is REQUIRED, not cosmetic: registration
        # refuses a design that declares `condition_scales` at
        # `schema_version=1` (change
        # `rtb-flow-condition-scale-declaration`).
        schema_version=2,
        strategy_id="flow-slice2-live-fixture",
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Minimal moving-average crossover fixture for the gated live E2E test.",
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
        # Audit finding F8: the SEMANTIC stage now gates `NOT_APPLICABLE`
        # exactly like `freeze_and_mint` does, so a design whose
        # acceptance examples are ALL prose-only can no longer reach
        # `GENERATED` -- it has no machine-checkable claim for the
        # diagnostic run to have observed. This fixture therefore carries
        # a STRUCTURED example.
        #
        # THE GATE IS NOW OPEN. The placeholder that used to sit here
        # (`fast_ma_delta=0.0`) named a key NO fixture ever emitted, so
        # the first real run landed on `ex-1: NOT_OBSERVED` and the loop
        # failed at SEMANTIC -- which is the correct verdict for a claim
        # nothing was ever logged about, not a bug in the stage.
        #
        # Two things changed to close it, and both had to change
        # together:
        #   1. `signal_logging.mq5` (the fixture this loop now
        #      generates) actually CALLS `Signal_Log()`, emitting one
        #      SIGNAL_EVAL record per closed bar. `good.mq5` includes
        #      SignalLogger.mqh but never calls it, and it must stay
        #      that way -- it is the canonical static-check fixture.
        #   2. The condition below names `ma_cross_up`, a key that
        #      fixture genuinely emits, at a value its declared logic
        #      genuinely produces.
        #
        # `ma_cross_up` is a 0/1 reading. Reading and expectation are
        # both exactly `1.0`, so the match is exact and the verdict tests
        # the LOGIC rather than the width of a tolerance window -- the
        # only other possible reading, `0.0`, sits far outside any
        # tolerance in play.
        #
        # Be precise about what `condition_scales` does here: NOTHING for
        # matching. `_condition_matches()` consults `scale` only inside
        # its `explicit_tolerance is not None` branch
        # (`semantics.py:499`), and no `condition_tolerances` entry is
        # declared for this key, so matching runs on the default relative
        # tolerance instead. The declaration's real effect is that it
        # forces `schema_version=2` at registration. It is kept because
        # the design genuinely IS a unit-interval reading and declaring
        # it honestly is the point of the scheme -- not because it is
        # what makes this example match.
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-1",
                given="the fast MA rose against the prior closed bar",
                expect="a long signal, and not a short one",
                conditions={"ma_cross_up": 1.0},
                condition_scales={"ma_cross_up": ConditionScale.UNIT_INTERVAL},
                expected_long_signal=True,
                expected_short_signal=False,
            ),
        ),
    )


@pytest.mark.real_terminal
class TestRealGenerationLoopEndToEnd:
    """The one genuinely real compile+smoke path for the generation
    loop: zero fakes for `compile_fn`/`smoke_fn` -- only `generate_mq5_fn`
    stays a trivial fake (this change ships no real codegen)."""

    def test_scaffold_and_generate_against_a_real_research_terminal(self, tmp_path) -> None:
        if not _OPT_IN:
            pytest.skip(
                "RTB_FLOW_E2E_OPT_IN is not set to '1'; this genuine end-to-end test "
                "requires an explicit opt-in even under -m real_terminal, so a "
                "provisioned research terminal is never touched by an ordinary "
                "marker selection alone."
            )

        if not _REGISTRY_PATH.exists():
            pytest.skip(f"project registry not found at {_REGISTRY_PATH}")

        registry = load_registry(_REGISTRY_PATH)

        try:
            terminal = registry.get(_TERMINAL_ID)
        except KeyError:
            pytest.skip(
                f"terminal {_TERMINAL_ID!r} is not declared in {_REGISTRY_PATH}; "
                "set RTB_E2E_TERMINAL_ID to an existing research-mode terminal id."
            )

        if not terminal.installed:
            pytest.skip(
                f"terminal {_TERMINAL_ID!r} (path {terminal.path!r}) is not installed on "
                "this machine; this genuine end-to-end test requires an actually-installed "
                "research terminal + MetaEditor."
            )

        approved = approve(registry, _TERMINAL_ID, research_prefix=_RESEARCH_PREFIX)

        # `signal_logging.mq5`, not `good.mq5`: the loop runs through
        # SEMANTIC, which needs a fixture that actually emits
        # SIGNAL_EVAL records (see `_minimal_design()`'s own comment).
        instrumented_source = (_FIXTURES_DIR / "signal_logging.mq5").read_text(encoding="utf-8")

        def _fake_generate(design: StrategyDesign, feedback: tuple) -> str:
            return instrumented_source

        # `staging_root` is the research terminal's OWN root directory
        # (task 11 remediation) -- `make_real_compile_fn()` never stages
        # directly at this path; it nests every staged copy under its
        # own dedicated `staging_root / "rtb-generation" / <candidate_id>`
        # subdirectory, so a `candidate_id` can never collide with (and
        # therefore never `rmtree()`) a real terminal-tree folder such
        # as `MQL5`/`Config`.
        staging_root = Path(terminal.path).parent
        dedicated_staging_dir = staging_root / "rtb-generation" / "live-e2e-candidate"
        deps = GenerationDeps(
            generate_mq5_fn=_fake_generate,
            compile_fn=make_real_compile_fn(approved, staging_root),
            smoke_fn=make_real_smoke_fn(
                approved,
                symbol="EURUSD",
                period="M15",
                from_date=date.today() - timedelta(days=30),
                to_date=date.today(),
                min_trades=1,
            ),
            diagnostic_backtest_fn=make_real_diagnostic_fn(
                approved,
                symbol="EURUSD",
                period="M15",
                from_date=date.today() - timedelta(days=30),
                to_date=date.today(),
            ),
        )
        limits = GenerationLimits(
            max_code_attempts=1,
            max_compile_repairs=0,
            max_static_repairs=0,
            max_smoke_repairs=0,
            max_semantic_repairs=0,
        )

        result = run_generation_loop(
            _minimal_design(),
            "live-e2e-candidate",
            deps,
            limits,
            workspace_root=tmp_path / "generation",
            kernel_root=DEFAULT_KERNEL_ROOT,
        )

        # Task 13 remediation: `GenerationResult.ex5_path`/`failed_stage`
        # are mutually exclusive by construction, so asserting "one of
        # the two is set" is tautologically true regardless of whether
        # generation actually succeeded -- assert the REAL success
        # signal instead: outcome kind AND an actual `.ex5` file on disk.
        assert result.kind is GenerationOutcomeKind.GENERATED
        assert result.ex5_path is not None and result.ex5_path.is_file()

        # Task 12 remediation proof: the adapter's dedicated staging
        # copy must never survive past this call -- nothing generated
        # leaks into the real research-terminal tree.
        assert not dedicated_staging_dir.exists()
