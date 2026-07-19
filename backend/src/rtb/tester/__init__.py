"""Strategy Tester runner (Phase 2).

Public API is wired incrementally as later PRs land: `compile_ea`,
`run_backtest`, and the `report` types are added once their modules
exist (design's Module Layout; tasks.md Phase 6, task 6.1). This PR1
slice (Foundation + launch guard) exposes the error hierarchy and the
fail-closed launch guard (`approve()`/`ApprovedTarget`).

Every terminal spawn added by later PRs MUST route through
`approve()` before touching a real process — see `rtb.tester.guard`
and the standing structural no-unguarded-spawn gate in
`backend/tests/test_tester_structural_guard.py`.
"""

from __future__ import annotations

from rtb.tester.errors import (
    BacktestError,
    CompileError,
    GuardRefusal,
    ReportParseError,
    TesterError,
)
from rtb.tester.guard import DEFAULT_RESEARCH_PREFIX, ApprovedTarget, approve

__all__ = [
    "ApprovedTarget",
    "BacktestError",
    "CompileError",
    "DEFAULT_RESEARCH_PREFIX",
    "GuardRefusal",
    "ReportParseError",
    "TesterError",
    "approve",
]
