"""Genuine real-terminal end-to-end test (PR6, task 6.2).

Marked `@pytest.mark.real_terminal` (registered in root `pyproject.toml`)
and DESELECTED BY DEFAULT via `addopts = "-m 'not mt5live and not
real_terminal'"` — `pytest backend/tests/` (no explicit `-m` override)
never collects a real spawn here. This is the ONLY test in the whole
Phase 2 suite that is allowed to actually launch a real research
terminal / MetaEditor; every other test in `backend/tests/test_tester_*`
uses an injected `ProcessRunner` fake and spawns nothing.

## What this proves when actually run

`approve() -> compile_ea() -> run_backtest() -> parse_report()` against
the REAL project registry (`config/terminals.yaml`) and a REAL
`research`-mode terminal — no `ProcessRunner` fake, no `FakeRunner`,
`SubprocessRunner` (the production runner) used implicitly via
`process.launch()`'s default. This is the genuine end-to-end path the
rest of the suite only ever exercises through doubles.

## Why this is skipped, not failing, on this machine

No MT5 research terminal is installed here (Phase 2 was built and
verified entirely via `FakeRunner`/`FakeCompileRunner`/
`FakeBacktestRunner` doubles — see PR1-PR5 apply-progress). Running this
test requires BOTH the `real_terminal` marker to be explicitly selected
(`pytest -m real_terminal ...`) AND an actual installed research
terminal — this file additionally guards with `pytest.skip()` at
runtime (not just the marker) so that even an explicit `-m real_terminal`
invocation on a machine without one degrades to a clean SKIP, never a
spurious failure or, far worse, a silent no-op "pass".

## KNOWN pre-existing mismatch (flagged, not fixed by this PR)

`config/terminals.yaml` (Phase 1, PR3) declares research terminals as
`research_01`/`research_02` with paths like
`C:/MT5/research_01/terminal64.exe` (lowercase, underscore). `guard.py`'s
`DEFAULT_RESEARCH_PREFIX` is `C:/MT5/Research-` (capitalized, hyphenated
— design's "Path defense" decision, matching Engram
`rtb-mt5/phase2-guard-hardening`'s own `Research-01` examples). These do
NOT match: `approve(registry, "research_01")` against the REAL project
registry, with the DEFAULT prefix, is refused by the path-prefix
defense-in-depth check even though the terminal's mode is `research`
(reproduced and confirmed during this PR's apply pass; see this PR's
apply-progress notes). This is a genuine configuration inconsistency
between Phase 1's `config/terminals.yaml` and Phase 2's guard default —
NOT something this PR fixes (`guard.py` and Phase 1 files are out of
scope for this apply pass). This test therefore accepts an EXPLICIT
`research_prefix` override via the `RTB_E2E_RESEARCH_PREFIX` environment
variable (defaulting to the guard's own default) so a real run against
the actual project config can still be exercised once that mismatch is
resolved (or once a locally-adjusted registry/prefix pairing is
supplied) — it does NOT silently loosen the guard's behavior for any
other test or any production code path.
"""

from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path

import pytest

from rtb.registry.loader import load_registry
from rtb.tester import run_research_pipeline
from rtb.tester.guard import DEFAULT_RESEARCH_PREFIX

_REPO_ROOT = Path(__file__).resolve().parents[2]
_REGISTRY_PATH = _REPO_ROOT / "config" / "terminals.yaml"

_TERMINAL_ID = os.environ.get("RTB_E2E_TERMINAL_ID", "research_01")
_RESEARCH_PREFIX = os.environ.get("RTB_E2E_RESEARCH_PREFIX", DEFAULT_RESEARCH_PREFIX)
_MQ5_PATH = os.environ.get("RTB_E2E_MQ5_PATH")

# Fix `phase-2-tester-hardening`, F1's real-terminal behavioral gate
# (below): the EA input name to vary, plus two distinct values it must
# produce a genuinely different backtest result for (e.g. a lot-size or
# stop-loss-pips parameter). Unset by default — this test degrades to
# SKIP without them, same runtime-skip discipline as every other guard
# in this file.
_E2E_INPUT_NAME = os.environ.get("RTB_E2E_INPUT_NAME")
_E2E_INPUT_VALUE_A = os.environ.get("RTB_E2E_INPUT_VALUE_A")
_E2E_INPUT_VALUE_B = os.environ.get("RTB_E2E_INPUT_VALUE_B")


@pytest.mark.real_terminal
class TestRealResearchTerminalEndToEnd:
    """The one genuinely real spawn path in this suite: approve a real
    research terminal from the real project registry, compile a real
    `.mq5`, run a real backtest, and parse the real produced report —
    zero fakes, zero doubles."""

    def test_full_pipeline_against_a_real_research_terminal(self) -> None:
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
                f"terminal {_TERMINAL_ID!r} (path {terminal.path!r}) is not "
                "installed on this machine; this genuine end-to-end test "
                "requires an actually-installed research terminal + MetaEditor."
            )

        if not _MQ5_PATH:
            pytest.skip(
                "RTB_E2E_MQ5_PATH is not set; this genuine end-to-end test "
                "requires a real .mq5 Expert Advisor source path to compile "
                "and backtest against a real terminal."
            )

        mq5_path = Path(_MQ5_PATH)
        if not mq5_path.exists():
            pytest.skip(f"RTB_E2E_MQ5_PATH {mq5_path!r} does not exist.")

        report = run_research_pipeline(
            registry,
            _TERMINAL_ID,
            mq5_path,
            symbol="EURUSD",
            period="M15",
            from_date=date.today() - timedelta(days=30),
            to_date=date.today(),
            research_prefix=_RESEARCH_PREFIX,
        )

        assert report.metrics.total_trades >= 0
        assert isinstance(report.deals, tuple)


@pytest.mark.real_terminal
class TestExpertParametersActuallyAffectTheRun:
    """Fix `phase-2-tester-hardening`, F1's BEHAVIORAL gate: this is
    the ONLY thing in the entire suite that can prove
    `ExpertParameters=` (resolved by a real terminal from its own
    `MQL5\\Profiles\\Tester\\` directory — an MT5 convention that cannot
    be exercised against `FakeBacktestRunner`, which never actually
    reads the `.ini`/`.set` the way a real terminal does) genuinely
    changes what the EA does, not merely that this codebase WROTE the
    right `.ini` line (already covered, without a real terminal, by
    `test_tester_backtest.py::TestExpertParametersWiring`).

    Runs the SAME EA twice, differing ONLY in one EA input value, and
    asserts the two produced reports are NOT identical — if
    `ExpertParameters=`/`MQL5\\Profiles\\Tester\\` resolution were ever
    silently broken again (e.g. a future MT5 build changing this
    convention), this is the test that would fail loudly, not silently
    keep passing on unaffected compiled defaults. Degrades to SKIP,
    never a false pass or a spurious failure, on any machine missing a
    real terminal or the extra `RTB_E2E_INPUT_*` environment
    configuration this specific scenario needs beyond the base E2E
    test's own requirements."""

    def test_two_input_values_produce_different_reports(self) -> None:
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
                f"terminal {_TERMINAL_ID!r} (path {terminal.path!r}) is not "
                "installed on this machine; this genuine end-to-end test "
                "requires an actually-installed research terminal + MetaEditor."
            )

        if not _MQ5_PATH:
            pytest.skip(
                "RTB_E2E_MQ5_PATH is not set; this genuine end-to-end test "
                "requires a real .mq5 Expert Advisor source path to compile "
                "and backtest against a real terminal."
            )

        mq5_path = Path(_MQ5_PATH)
        if not mq5_path.exists():
            pytest.skip(f"RTB_E2E_MQ5_PATH {mq5_path!r} does not exist.")

        if not (_E2E_INPUT_NAME and _E2E_INPUT_VALUE_A and _E2E_INPUT_VALUE_B):
            pytest.skip(
                "RTB_E2E_INPUT_NAME/RTB_E2E_INPUT_VALUE_A/RTB_E2E_INPUT_VALUE_B "
                "are not all set; this scenario requires an EA input name and "
                "two distinct values known to produce a different backtest "
                "outcome (e.g. a lot-size or stop-loss-pips input)."
            )

        report_a = run_research_pipeline(
            registry,
            _TERMINAL_ID,
            mq5_path,
            symbol="EURUSD",
            period="M15",
            from_date=date.today() - timedelta(days=30),
            to_date=date.today(),
            inputs={_E2E_INPUT_NAME: _E2E_INPUT_VALUE_A},
            research_prefix=_RESEARCH_PREFIX,
        )
        report_b = run_research_pipeline(
            registry,
            _TERMINAL_ID,
            mq5_path,
            symbol="EURUSD",
            period="M15",
            from_date=date.today() - timedelta(days=30),
            to_date=date.today(),
            inputs={_E2E_INPUT_NAME: _E2E_INPUT_VALUE_B},
            research_prefix=_RESEARCH_PREFIX,
        )

        assert report_a.metrics != report_b.metrics, (
            "two backtests differing only in one EA input value produced "
            "IDENTICAL metrics; ExpertParameters=/MQL5\\Profiles\\Tester\\ "
            "resolution may be silently broken — inputs are not reaching "
            "the EA."
        )
