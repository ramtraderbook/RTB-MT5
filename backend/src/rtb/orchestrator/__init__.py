"""`rtb.orchestrator` -- the single-candidate research-factory driver
(Phase 9a).

Synchronous, state-dispatched driver (`rtb.orchestrator.driver.
run_candidate_pipeline()`) that takes an already-generated candidate
through the full gate chain -- IS/OOS backtests, walk-forward,
sensitivity, and Monte Carlo gates, and package freezing -- feeding
every gate the candidate's REAL persisted inputs. Composes existing
sanctioned capabilities (`rtb.campaign`, `rtb.tester`, `rtb.storage`,
the walk-forward/sensitivity/Monte-Carlo robustness engines) and
introduces no new state, schema, or capability.

Safety invariant: this package reaches the tester ONLY via the
existing guarded entry points (`rtb.tester.backtest.run_backtest`,
`rtb.walkforward.runner.run_walk_forward`,
`rtb.sensitivity.runner.run_sensitivity` -- each of which, in turn,
only ever spawns a process through `rtb.tester.process.launch()`).
This package never imports `subprocess`, never constructs a
trade-mutation surface, and never targets a foreign/`audit_readonly`
terminal.
"""

from __future__ import annotations
