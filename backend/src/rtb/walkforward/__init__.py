"""`rtb.walkforward` -- deterministic walk-forward robustness
orchestration over a candidate's in-sample range (change
`campaign-walk-forward`).

Public surface: `WalkForwardConfig`, `FoldWindow`, `FoldResult`,
`WalkForwardResult`, `build_walk_forward_result()`,
`generate_fold_windows()`, `run_walk_forward()`, and the typed error
hierarchy (`WalkForwardError` and its subclasses).

PR1: `config`, `folds`, `models`, `errors`. PR2 (this state) adds
`runner.py` -- `run_walk_forward()`, the per-fold orchestrator looping
the existing `rtb.tester.backtest.run_backtest()`.

`run_walk_forward` is re-exported LAZILY (PEP 562, change
`campaign-config-bound-at-creation`), copying `rtb.storage.__init__`'s
own `jd-fix-round-1` FIX-7 treatment of `rtb.storage.ingest` verbatim.
Reason: `rtb.walkforward.runner` imports `rtb.tester.backtest`, so an
EAGER re-export here made merely importing the leaf
`rtb.walkforward.config` -- a 5-field frozen dataclass that depends on
nothing but `rtb.walkforward.errors` -- drag the entire `rtb.tester`
process-launch surface into the importing process. `rtb.api` now needs
that config type to validate a campaign's declared robustness config at
creation time, and spec `terminal-permissions` requirement "rtb.api
Never Imports rtb.tester" forbids the transitive load (pinned in a
fresh subprocess by `backend/tests/test_permissions.py::
TestApiModuleCoveredByStructuralScan::
test_importing_rtb_api_app_does_not_load_rtb_tester_at_runtime`).

Nothing about the public surface changes: `from rtb.walkforward import
run_walk_forward` and `rtb.walkforward.run_walk_forward` both still
resolve, through `__getattr__` below, to the identical function object.
Every in-repo caller already imports `rtb.walkforward.runner` directly
(`rtb.orchestrator.driver`), so the lazy path is only exercised by the
package-level re-export itself.
"""

from __future__ import annotations

from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.errors import (
    FoldExecutionError,
    FoldWindowError,
    InsufficientFoldTradesError,
    WalkForwardError,
)
from rtb.walkforward.folds import generate_fold_windows, parse_utc_date
from rtb.walkforward.models import (
    FoldResult,
    FoldWindow,
    WalkForwardResult,
    build_walk_forward_result,
)

# The names resolved on demand from `rtb.walkforward.runner` -- see the
# module docstring. Kept as a frozenset so `__getattr__`/`__dir__` below
# share ONE list and can never disagree about which names are lazy.
_LAZY_RUNNER_ATTRS = frozenset({"run_walk_forward"})

__all__ = [
    "FoldExecutionError",
    "FoldResult",
    "FoldWindow",
    "FoldWindowError",
    "InsufficientFoldTradesError",
    "WalkForwardConfig",
    "WalkForwardError",
    "WalkForwardResult",
    "build_walk_forward_result",
    "generate_fold_windows",
    "parse_utc_date",
    "run_walk_forward",
]


def __getattr__(name: str) -> object:
    """PEP 562 lazy module attribute lookup -- imports
    `rtb.walkforward.runner` (and, transitively, `rtb.tester`) only on
    first access of one of `_LAZY_RUNNER_ATTRS`, not at
    `rtb.walkforward` package-import time. Every other attribute not
    already bound above is a genuine `AttributeError`, matching normal
    module behavior."""
    if name in _LAZY_RUNNER_ATTRS:
        from rtb.walkforward import runner as _runner

        return getattr(_runner, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    """Introspection-only (PEP 562): merges the module's own globals with
    `_LAZY_RUNNER_ATTRS` so `dir(rtb.walkforward)` surfaces the lazily
    re-exported name too. No behavior change -- `__getattr__` above is
    still the only thing that actually resolves it."""
    return sorted(set(globals()) | _LAZY_RUNNER_ATTRS)
