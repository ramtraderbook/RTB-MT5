"""Typed errors for `rtb.campaign` — the pure-orchestration layer's own
error hierarchy (task 3.5, change `phase-4-campaign-state-machine`,
PR2).

These are intentionally independent of `rtb.storage.errors`, even
though a couple of names overlap conceptually (design decision "New
`rtb/campaign/` package = pure orchestration"): `rtb.campaign.machine`
and `rtb.campaign.limits` never raise or catch `rtb.storage` exception
types as part of their own control flow, so the state machine and
limit guards stay testable and reasoned about without importing
storage internals. `rtb.storage.campaigns` repository calls *within*
this package still surface `rtb.storage.errors.OOSWriteOnceViolationError`
for raw trigger races (see `machine.transition()` docstring); that is
a distinct, storage-layer exception type and is never confused with
`rtb.campaign.errors.OOSWriteOnceViolationError` below.

- `IllegalTransitionError`: raised by `rtb.campaign.machine.transition()`
  when `(current_state, target_state)` is absent from
  `rtb.campaign.states.CANDIDATE_TRANSITIONS` (spec
  `campaign-state-machine`, requirement "Only Table-Defined Transitions
  Succeed") — fail closed, no mutation performed.
- `CampaignClosedError`: raised when a transition is attempted against
  a campaign whose `state` is not `ACTIVE` (already `CAMPAIGN_REJECTED`
  or `COMPLETED`) — no mutation performed.
- `OOSWriteOnceViolationError`: raised by
  `rtb.campaign.machine.transition()` when the caller attempts to enter
  `OUT_OF_SAMPLE_PASSED` directly. That state is writable ONLY via
  `rtb.campaign.service.record_oos_result()` (PR3, the one-look OOS
  service) — never through the generic transition function (spec
  `oos-write-once-lock`).
- `MissingLimitsError`: raised by
  `rtb.campaign.limits.CampaignLimits.from_mapping()` when any of the
  six required limit keys is absent or non-positive (spec
  `campaign-limits`) — the campaign-package-local twin of
  `rtb.storage.errors.MissingLimitsError` (storage already enforces
  this at `CampaignRepository.create()`; this is the domain-layer
  guard for constructing a `CampaignLimits` value directly).
- `CampaignLimitExceededError`: raised by
  `rtb.campaign.limits.enforce_campaign_limits()` AFTER it has already
  rejected the campaign (`CAMPAIGN_REJECTED`) and appended the audit
  `transition_log` row, in the same transaction (spec `campaign-limits`,
  requirement "Exceeding Any Limit Deterministically Rejects the
  Campaign").
- `CandidateOwnershipError`: raised by
  `rtb.campaign.service.record_oos_result()` as GUARD 5 -- the LAST
  guard, added AFTER guards 1-4 so existing guard-order error precedence
  is untouched (change `phase-4b-resilience-hardening`, WU-4, folded-in
  Phase 4 Judgment Day residual #2, Engram
  `rtb-mt5/phase4-judgment-day`) -- when `candidate.campaign_id !=
  campaign.id`. Before this guard existed, that mismatch only surfaced
  as a raw `sqlite3.IntegrityError` bubbling up from the `oos_results`
  INSERT (caught and re-raised as
  `OOSWriteOnceViolationError` only for the write-once race case, never
  for a genuine ownership mismatch) -- this typed error makes the
  mismatch explicit and fails BEFORE any mutation is attempted.
- `FoldConfinementError`: raised by
  `rtb.campaign.walk_forward_gate.evaluate_walk_forward_gate()`'s
  defense-in-depth guards (change `campaign-walk-forward`, Judgment Day
  hardening round; extended by the Residual A config-binding fix) when
  EITHER a `WalkForwardResult`'s fold windows fall outside the
  campaign's own persisted `[train_start_utc, oos_start_utc)` bounds --
  a wrong `oos_start` at fold-generation time must never be allowed to
  persist OOS-crossing evidence as a passing walk-forward evaluation --
  OR the caller-supplied `config: WalkForwardConfig`'s canonical JSON
  (`rtb.campaign.robustness_config_store.canonical_config_json()`) does
  not equal the campaign's own persisted canonical `walk_forward_json`
  row (`rtb.storage.campaigns.CampaignRobustnessConfigRepository`,
  migration 013) -- mirroring `MonteCarloEvidenceError`'s and
  `SensitivityEvidenceError`'s own config-binding checks. Pure, no DB
  access beyond the read-only config-row lookup, no mutation performed;
  mirrors `CandidateOwnershipError`'s fail-before-any-write shape.
- `SensitivityEvidenceError`: raised by
  `rtb.campaign.sensitivity_gate.evaluate_sensitivity_gate()`'s
  defense-in-depth guard (change `campaign-sensitivity`, Phase 5 FINAL
  slice; extended by the Residual A config-binding fix) when a
  `SensitivityResult`'s `base_params` do not match the candidate's own
  persisted `params_json`, no baseline grid point is present, `grid_
  points`/`point_results` do not correspond one-to-one, the supplied
  evaluation window falls outside the campaign's own persisted
  `[train_start_utc, oos_start_utc)` bounds, OR the caller-supplied
  `config: SensitivityConfig`'s canonical JSON does not equal the
  campaign's own persisted canonical `sensitivity_json` row (`rtb.
  storage.campaigns.CampaignRobustnessConfigRepository`, migration
  013) -- a grid computed around a DIFFERENT candidate's optimum, over a
  window that touches the locked OOS range, or against an unbound
  (caller-inflated) config must never be allowed to persist as a passing
  sensitivity evaluation. Pure, no DB access beyond the read-only
  config-row lookup, no mutation performed; mirrors `FoldConfinementError`'s
  shape exactly.
- `OptimizationEvidenceError`: raised by
  `rtb.campaign.optimization_gate.evaluate_optimization_gate()`'s
  evidence guard (change `phase-9b-candidate-optimization`) when an
  `OptimizationResult`'s `base_params` do not match the candidate's own
  persisted `params_json`, regenerating the grid from the candidate's
  own params and the TRUSTED `OptimizationConfig` does not exactly equal
  the supplied `result.grid_points` (a STRONGER binding than the other
  robustness gates' OAT-diff check), or the supplied evaluation window
  falls outside the campaign's own persisted `[train_start_utc,
  oos_start_utc)` bounds. Pure, no DB access, no mutation performed;
  mirrors `SensitivityEvidenceError`'s shape.
- `AggregateMismatchError`: ONE shared error (change
  `gate-aggregate-trust-hardening`) raised by all three robustness
  gates' own `_validate_*_aggregates()` guards --
  `rtb.campaign.walk_forward_gate._validate_walk_forward_aggregates()`,
  `rtb.campaign.sensitivity_gate._validate_sensitivity_aggregates()`,
  and `rtb.campaign.montecarlo_gate._validate_monte_carlo_aggregates()`
  -- when a caller-supplied result's self-reported aggregate fields do
  not match a fresh, independent recompute/re-run over the SAME
  underlying inputs (`build_walk_forward_result()`,
  `build_sensitivity_result()` with the config-trusted
  `max_neighbor_profit_degradation`, or `run_monte_carlo()`
  respectively). The message names the gate, the first mismatching
  field (in declared-field order), and both the recomputed and the
  supplied value. Each guard runs BEFORE any state mutation, alongside
  the existing evidence-binding/confinement guards, and never lets the
  underlying builder/engine error type leak: `FoldWindowError`,
  `GridSpecError`, and the Monte-Carlo engine's `ValueError` (raised
  when `config.seed is None`) are all laundered into this one type
  instead. A caller-supplied result that agrees with the recompute in
  every field is unaffected -- this guard only ever rejects, it never
  auto-corrects. The field-by-field comparison itself is NaN-aware
  (Fix 2, resilience hardening round): two `float` fields (including
  nested ones, e.g. inside a `fold_results`/`point_results`/`methods`
  tuple element) count as EQUAL when they are numerically `==` OR BOTH
  are `NaN` -- a byte-identical result carrying a `NaN` statistic is no
  longer misreported as tampering. Centralized in the ONE shared
  `_raise_if_aggregate_mismatch()` helper below (Fix 6) all three
  guards call, so this equality rule and the first-mismatch reporting
  can never drift apart across the three gates again. NOTE: an
  out-of-range TRUSTED `max_neighbor_profit_degradation` passed to
  `_validate_sensitivity_aggregates()` is a caller/config programming
  error, not a result-aggregate mismatch, and is raised as a plain
  `ValueError` instead (change `gate-aggregate-trust-hardening`, Fix 4)
  -- `AggregateMismatchError` is reserved solely for genuine
  recompute/re-run mismatches and laundered builder/engine errors.
- `CampaignUsageComputationError`: raised by `rtb.campaign.usage.
  compute_campaign_usage()` (change `campaign-usage-computation`) when a
  derivation cannot complete: `campaign.created_at_utc` or the injected
  `now_utc` is not a parseable ISO-8601 UTC timestamp, or the
  `candidates` COUNT query raises a `sqlite3.Error` (wrapped with `raise
  ... from exc` so the original failure stays attached as `__cause__`).
  A `CampaignError` subclass so it rides
  `mcp.verification._make_freeze_and_mint_handler`'s existing `except
  (CampaignError, StorageError)` clause into the structured MCP error
  envelope, rather than surfacing as a bare `ValueError`/`sqlite3.Error`
  with a confusing name -- no mutation performed.
- `CampaignRuntimeOrderingError`: raised by `rtb.campaign.usage.
  compute_campaign_usage()` (change `campaign-usage-computation`) when
  the injected `now_utc` is STRICTLY earlier than the campaign's own
  persisted `created_at_utc` -- an ordering violation, never clamped to
  `0`. `max_campaign_runtime_seconds` is checked with `>=` (equal-or-over
  violates, `rtb.campaign.limits.first_violated_limit`), so
  under-reporting elapsed runtime is the permissive direction; a clamp
  to `0` would be the maximal under-report and would silently disable
  the runtime ceiling for the remainder of a campaign already known to
  have an inconsistent clock reading (design.md Decision 1, reversing
  this change's own first-draft proposal). `elapsed == 0.0` is NOT an
  ordering violation and does not raise this error -- only a strictly
  negative difference does. No mutation performed.
- `TickDatasetMismatchError`: raised by `rtb.storage.campaigns.
  CampaignTickDatasetRepository.put_once()` (migration 020, SDD change
  `campaign-tick-data-pinning`) when a `(campaign_id, symbol)` pair's
  persisted canonical tick-dataset pin already exists and the caller's
  newly-observed `snapshot_json`/`snapshot_sha256` disagree with the
  already-persisted values -- no mutation performed. The row is
  write-once per `(campaign_id, symbol)` pair
  (`rtb.orchestrator.driver.run_candidate_pipeline()`'s required
  `tick_pin_terminal_dir` seam persists it once per drive, immediately
  after the existing `campaign_robustness_configs` binding); this error
  fires only when a LATER drive for the SAME pair observes a
  genuinely DIFFERENT tick dataset than the FIRST drive pinned, never on
  the first write itself. Structural twin of
  `RobustnessConfigMismatchError` above.
- `IncompleteApprovalEvidenceError`: raised by
  `rtb.campaign.approval_gate.freeze_approved_package()`'s missing-
  evidence guard (change `phase-6-approved-package-freezing`, spec
  `approved-package-freezing`, requirement "Missing-Evidence Guard Fails
  Closed") when any of the four upstream evidence rows (`oos_results`,
  `walk_forward_results`, `sensitivity_results`, `monte_carlo_results`)
  is missing, `passed=0`, the `oos_results` row is not bound to THIS
  candidate, or `candidate.lineage_strategy_id` does not match the
  supplied `strategy.strategy_id` -- no mutation performed. This gate
  never re-runs the underlying robustness engines to re-verify
  aggregates (spec requirement "Freeze Trusts Guarded Evidence Rows");
  it only checks presence and the `passed` flag each row's own guarded
  writer already established.
- `ApprovalFreezeViolationError`: raised by
  `rtb.campaign.machine.transition()` when the caller attempts to enter
  `APPROVED_FOR_DEMO` directly (change `phase-6-approved-package-
  freezing`, spec `campaign-state-machine` delta, requirement "Only
  Table-Defined Transitions Succeed"). That state is writable ONLY via
  `rtb.campaign.approval_gate.freeze_approved_package()` -- never
  through the generic transition function -- mirroring
  `OOSWriteOnceViolationError`'s exact bypass-attempt shape for
  `OUT_OF_SAMPLE_PASSED`.
- `RobustnessGateWriteOnceViolationError`: raised by
  `rtb.campaign.machine.transition()` when the caller attempts to enter
  `WALK_FORWARD_PASSED`, `SENSITIVITY_PASSED`, or `MONTE_CARLO_PASSED`
  directly (change `state-machine-structural-hardening`, spec
  `campaign-state-machine` delta, requirement "Only Table-Defined
  Transitions Succeed"). Those three states are writable ONLY via their
  own sanctioned gate --
  `rtb.campaign.walk_forward_gate.evaluate_walk_forward_gate()`,
  `rtb.campaign.sensitivity_gate.evaluate_sensitivity_gate()`, and
  `rtb.campaign.montecarlo_gate.evaluate_monte_carlo_gate()`
  respectively -- never through the generic transition function --
  mirroring `OOSWriteOnceViolationError`'s and
  `ApprovalFreezeViolationError`'s exact bypass-attempt shape. ONE
  shared error type across all three targets (`AggregateMismatchError`
  shared-error precedent), distinguishing them from the OOS/freeze
  refusals while keeping each gate the sole path to its own state.
- `StaleCandidateStateError`: raised by `rtb.campaign.machine.
  transition()` and `rtb.campaign.service.record_oos_result()` (Phase 4
  multi-agent Judgment Day hardening, finding F2) when the candidate
  row's actual on-disk `state` no longer matches the caller-supplied
  snapshot at the moment of the compare-and-swap `UPDATE ... WHERE id =
  ? AND state = ?` -- a concurrent modification / stale snapshot. No
  mutation is committed: the failed compare-and-swap's `rowcount` is 0,
  and raising inside the enclosing `with transaction(conn):` block rolls
  back the whole write, including any earlier statement in the same
  transaction (e.g. `record_oos_result()`'s `oos_results` INSERT).
- `MonteCarloEvidenceError`: raised by
  `rtb.campaign.montecarlo_gate.evaluate_monte_carlo_gate()`'s
  evidence-binding guard (JD round-1 FIX 1) when the caller-supplied
  `series`/`real_max_drawdown`/`backtest_id` are not bound to the
  candidate's own persisted `oos_results` row and its real backtest: no
  same-candidate `oos_results` row with a non-null `backtest_id` exists,
  a caller-supplied `backtest_id` disagrees with the persisted OOS
  `backtest_id`, `real_max_drawdown` does not exactly equal the
  persisted backtest's own `max_drawdown`, or `series` does not exactly
  equal `extract_pnl_series()` re-derived from the persisted backtest's
  own deals -- no mutation performed. Closes the gap where a caller
  could pass a fabricated `real_max_drawdown=0.0` (trivially `<=` any
  non-negative `dd_p90`) alongside a self-consistent but fabricated
  `series` and pass the gate for ANY candidate, regardless of its real
  OOS outcome -- the only one of the three robustness gates that
  previously bound none of its numeric evidence to the candidate's own
  persisted inputs (walk-forward confines fold dates, sensitivity binds
  base_params + window). Runs AFTER the O(1) ownership + in_transaction
  guards (cheapest first) and BEFORE the expensive aggregate re-run
  (cheap-reject a forged input before paying for a full Monte-Carlo
  re-run), read-only, no mutation, OUTSIDE the transaction.
- `RobustnessConfigMismatchError`: raised by `rtb.storage.campaigns.
  CampaignRobustnessConfigRepository.put_once()` (migration 013, closes
  Judgment Day round-1's documented "Residual A" -- the `config` binding
  gap `MonteCarloEvidenceError`'s own module-docstring entry above
  previously left open) when a campaign's canonical robustness config
  row already exists and the caller's newly-supplied canonical JSON for
  any of the four configs (`walk_forward`, `sensitivity`, `monte_carlo`,
  `optimization`) does not exactly equal the ALREADY-PERSISTED canonical
  JSON for that same config kind -- no mutation performed. The row is
  write-once per campaign (`rtb.orchestrator.driver.
  run_candidate_pipeline()` persists it once, before its dispatch loop,
  idempotently across every candidate the campaign ever drives); this
  error fires only when a LATER write for the SAME campaign disagrees
  with the FIRST one, never on the first write itself. See `rtb.campaign.
  robustness_config_store` for the canonical-JSON serialization each of
  the three robustness gates (`montecarlo_gate`, `sensitivity_gate`,
  `walk_forward_gate`) also uses to bind its own caller-supplied
  `config` against this SAME persisted row -- closing exactly the gap
  `MonteCarloEvidenceError`'s entry above used to describe as unclosed.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from typing import Any

__all__ = [
    "AggregateMismatchError",
    "ApprovalFreezeViolationError",
    "BacktestLineageMismatchError",
    "CampaignClosedError",
    "CampaignError",
    "CampaignLimitExceededError",
    "CampaignRuntimeOrderingError",
    "CampaignUsageComputationError",
    "CandidateOwnershipError",
    "FoldConfinementError",
    "IllegalTransitionError",
    "IncompleteApprovalEvidenceError",
    "MissingLimitsError",
    "MonteCarloEvidenceError",
    "OOSWriteOnceViolationError",
    "OptimizationEvidenceError",
    "RobustnessConfigMismatchError",
    "RobustnessGateWriteOnceViolationError",
    "SensitivityEvidenceError",
    "WalkForwardEvidenceError",
    "StaleCandidateStateError",
    "TickDatasetMismatchError",
]


class CampaignError(Exception):
    """Base class for every typed error raised by `rtb.campaign`."""


class IllegalTransitionError(CampaignError):
    """The requested candidate state transition is not in
    `rtb.campaign.states.CANDIDATE_TRANSITIONS`."""


class CampaignClosedError(CampaignError):
    """The campaign is not `ACTIVE` (already `CAMPAIGN_REJECTED` or
    `COMPLETED`); no further transitions are accepted."""


class OOSWriteOnceViolationError(CampaignError):
    """Direct attempt to enter `OUT_OF_SAMPLE_PASSED` through
    `rtb.campaign.machine.transition()` — only
    `rtb.campaign.service.record_oos_result()` (PR3) may write that
    state."""


class MissingLimitsError(CampaignError):
    """A `CampaignLimits` value is missing one of the six required
    keys, or a key is present but not a positive number."""


class CampaignLimitExceededError(CampaignError):
    """One of the six campaign limits was exceeded — raised AFTER the
    campaign has already been rejected (`CAMPAIGN_REJECTED`) and the
    audit `transition_log` row appended, in the same transaction."""


class CampaignUsageComputationError(CampaignError):
    """`rtb.campaign.usage.compute_campaign_usage()` could not complete a
    derivation: `campaign.created_at_utc` or the injected `now_utc` is
    not a parseable ISO-8601 UTC timestamp, or the `candidates` COUNT
    query raised a `sqlite3.Error` -- wrapped here (`raise ... from exc`)
    rather than left as a raw `sqlite3.Error`/`ValueError`, so it rides
    the existing `except (CampaignError, StorageError)` clause into the
    structured MCP error envelope. No mutation performed."""


class CampaignRuntimeOrderingError(CampaignError):
    """`rtb.campaign.usage.compute_campaign_usage()`'s injected `now_utc`
    is STRICTLY earlier than the campaign's own persisted
    `created_at_utc` -- an ordering violation (a corrupted timestamp or a
    stepped clock), never clamped to `0` (design.md Decision 1 for
    change `campaign-usage-computation`, reversing that change's own
    first-draft proposal): the runtime ceiling is checked with `>=`, so
    under-reporting elapsed runtime is the permissive direction, and a
    clamp to `0` would be the maximal under-report, silently disabling
    the ceiling for the rest of a campaign already known to have an
    inconsistent clock. `elapsed == 0.0` is not an ordering violation and
    does not raise this error. No mutation performed."""


class CandidateOwnershipError(CampaignError):
    """`record_oos_result()`'s GUARD 5 (LAST): `candidate.campaign_id`
    does not match `campaign.id` — no mutation performed. Replaces what
    would otherwise surface as a raw `sqlite3.IntegrityError` from the
    `oos_results` INSERT with an explicit, typed, fail-before-any-write
    error."""


class FoldConfinementError(CampaignError):
    """`evaluate_walk_forward_gate()`'s cross-validation guard: a fold
    window or fold result in the caller-supplied `WalkForwardResult`
    falls outside the campaign's own persisted `[train_start_utc,
    oos_start_utc)` bounds, or one of those bound/date strings could
    not be parsed as a contractually-UTC date — no mutation performed.
    ALSO raised (Judgment Day round-1 "Residual A" closure) when the
    caller-supplied `config: WalkForwardConfig`'s canonical JSON does
    not equal the campaign's own persisted canonical `walk_forward_json`
    row — a walk-forward config-binding mismatch, not a fold-window/date
    violation — see `walk_forward_gate._validate_walk_forward_config_
    binding()`."""


class WalkForwardEvidenceError(CampaignError):
    """`evaluate_walk_forward_gate()`'s regenerate-and-compare guard: a
    caller-supplied `WalkForwardResult` declares fold windows that are
    not the ones the campaign's own immutable dates and its pinned
    `WalkForwardConfig` generate -- no mutation performed.

    Distinct from `FoldConfinementError`, which asks only whether each
    window is non-inverted and inside the in-sample range. Confinement
    accepts repeated or overlapping windows: five copies of one
    cherry-picked week sit inside that range just as happily as five
    disjoint ones, and only the second is walk-forward evidence. This
    error is what closes that gap, mirroring
    `SensitivityEvidenceError`'s own regenerate-and-compare role."""


class SensitivityEvidenceError(CampaignError):
    """`evaluate_sensitivity_gate()`'s cross-validation guard: a
    caller-supplied `SensitivityResult`'s `base_params` do not match the
    candidate's own persisted `params_json`, no baseline grid point is
    present, `grid_points`/`point_results` do not correspond one-to-one,
    the supplied evaluation window falls outside the campaign's own
    persisted `[train_start_utc, oos_start_utc)` bounds, or one of those
    bound/date strings could not be parsed as a contractually-UTC date
    — no mutation performed."""


class AggregateMismatchError(CampaignError):
    """Raised by `_validate_walk_forward_aggregates()`,
    `_validate_sensitivity_aggregates()`, or
    `_validate_monte_carlo_aggregates()` (one shared error across all
    three robustness gates -- see this class's own module-docstring
    entry) when a caller-supplied result's self-reported aggregate
    fields do not equal a fresh, independent recompute/re-run over the
    same underlying inputs — no mutation performed. Equality is
    NaN-aware (see `_raise_if_aggregate_mismatch()` below): a NaN field
    that agrees with the recompute's own NaN is NOT a mismatch;
    anything else (finite-vs-different-finite, or NaN-vs-finite) still
    is. Reserved solely for genuine recompute/re-run mismatches and
    laundered builder/engine errors -- an out-of-range TRUSTED
    threshold passed to a guard is a separate, plain `ValueError`
    (Fix 4), never this type."""


class IncompleteApprovalEvidenceError(CampaignError):
    """`freeze_approved_package()`'s missing-evidence guard: one of the
    four required upstream evidence rows is missing, `passed=0`, the
    `oos_results` row is not bound to this candidate, or
    `candidate.lineage_strategy_id` does not match the supplied
    strategy's identity -- no mutation performed."""


class ApprovalFreezeViolationError(CampaignError):
    """Direct attempt to enter `APPROVED_FOR_DEMO` through
    `rtb.campaign.machine.transition()` — only
    `rtb.campaign.approval_gate.freeze_approved_package()` may write
    that state (spec `approved-package-freezing`)."""


class OptimizationEvidenceError(CampaignError):
    """`evaluate_optimization_gate()`'s cross-validation guard (change
    `phase-9b-candidate-optimization`): raised when a caller-supplied
    `OptimizationResult`'s `base_params` does not match the candidate's
    own persisted `params_json`, or -- the stronger, regenerate-and-
    compare defense-in-depth this gate applies (unlike the OAT-diff
    binding the other robustness gates use) -- regenerating
    `rtb.optimization.grid.generate_optimization_grid(candidate_params,
    config)` from the candidate's own params and the TRUSTED
    `OptimizationConfig` does not exactly equal `result.grid_points`, or
    the supplied evaluation window falls outside the campaign's own
    persisted `[train_start_utc, oos_start_utc)` bounds -- no mutation
    performed. Mirrors `SensitivityEvidenceError`'s shape."""


class RobustnessGateWriteOnceViolationError(CampaignError):
    """Direct attempt to enter `WALK_FORWARD_PASSED`, `SENSITIVITY_PASSED`,
    or `MONTE_CARLO_PASSED` through `rtb.campaign.machine.transition()` —
    each state is writable ONLY via its own sanctioned gate --
    `rtb.campaign.walk_forward_gate.evaluate_walk_forward_gate()`,
    `rtb.campaign.sensitivity_gate.evaluate_sensitivity_gate()`, or
    `rtb.campaign.montecarlo_gate.evaluate_monte_carlo_gate()`
    respectively -- never through the generic transition function (spec
    `state-machine-structural-hardening`)."""


class StaleCandidateStateError(CampaignError):
    """Raised by `rtb.campaign.machine.transition()` and
    `rtb.campaign.service.record_oos_result()` (Phase 4 multi-agent
    Judgment Day hardening, finding F2) when the candidate row's actual
    on-disk `state` no longer matches the caller-supplied snapshot at the
    moment of the compare-and-swap `UPDATE ... WHERE id = ? AND state =
    ?` -- a concurrent modification / stale snapshot. No mutation is
    committed."""


class MonteCarloEvidenceError(CampaignError):
    """`evaluate_monte_carlo_gate()`'s evidence-binding guard (JD
    round-1 FIX 1, extended by the Residual A config-binding fix): the
    caller-supplied `series`/`real_max_drawdown`/`backtest_id`/`config`
    are not bound to the candidate's own persisted `oos_results` row and
    its real backtest, or to the campaign's own persisted canonical
    Monte-Carlo config -- see this class's own module-docstring entry
    for the exact conditions checked -- no mutation performed."""


class RobustnessConfigMismatchError(CampaignError):
    """`rtb.storage.campaigns.CampaignRobustnessConfigRepository.
    put_once()`'s write-once verification: a campaign's persisted
    canonical robustness config row already exists, and the caller's
    newly-supplied canonical JSON for one of the four configs disagrees
    with the already-persisted value for that same config kind -- no
    mutation performed. See this class's own module-docstring entry for
    the full write-once/Residual-A context."""


class TickDatasetMismatchError(CampaignError):
    """`rtb.storage.campaigns.CampaignTickDatasetRepository.put_once()`'s
    write-once verification (migration 020, SDD change
    `campaign-tick-data-pinning`): a `(campaign_id, symbol)` pair's
    persisted canonical tick-dataset pin already exists, and the
    caller's newly-observed `snapshot_json`/`snapshot_sha256` disagree
    with the already-persisted values -- no mutation performed. See
    this class's own module-docstring entry for the full write-once
    context; structural twin of `RobustnessConfigMismatchError`."""


class BacktestLineageMismatchError(CampaignError):
    """Raised by `rtb.campaign.service.record_oos_result()` (Phase 6
    finding F-B, migration-014 `oos_results_backtest_matches_candidate_
    lineage` provenance guard) when the caller-supplied `backtest_id`
    references a `backtests` row whose `strategy_id` does not match the
    candidate's own `lineage_strategy_id` -- i.e. the OOS evidence would
    be bound to a backtest produced under a DIFFERENT strategy than the
    candidate's lineage. The migration-014 BEFORE INSERT trigger aborts
    the write at the DB layer; this typed error is what
    `record_oos_result()`'s `IntegrityError` handler re-raises for that
    specific abort, preserving the service's typed-error discipline. No
    mutation committed."""


def _aggregate_equal(a: Any, b: Any) -> bool:
    """NaN-aware, recursive equality used by
    `_raise_if_aggregate_mismatch()` (change `gate-aggregate-trust-
    hardening`, Fix 2): two `float` values are EQUAL when `a == b` OR
    both are `float` `NaN` (`float("nan") != float("nan")` under plain
    `==`, which would otherwise falsely report a byte-identical
    NaN-carrying field as a mismatch). Tuple/sequence-valued fields
    (e.g. `WalkForwardResult.fold_windows`, `MonteCarloResult.methods`)
    and nested dataclass elements (e.g. each `FoldResult`/
    `GridPointResult` inside such a tuple) are compared element-wise/
    field-wise under this SAME rule, so a `NaN` nested two levels deep
    is still recognized as equal to itself rather than only at the top
    level. Mapping-valued fields (e.g. `SensitivityResult.base_params`,
    `GridPoint.params`) are compared key-set-then-value-wise under this
    SAME rule too (defense-in-depth, resilience hardening round): today
    every builder passes those dicts through by reference, so plain
    `==` already handles a NaN value via CPython's per-object identity
    shortcut, but a future builder that reconstructs the mapping with
    fresh float objects must not silently reintroduce the NaN
    false-reject inside a dict. A key set mismatch is UNEQUAL; equal
    key sets compare each value recursively. Anything else falls back
    to plain `==`."""
    if isinstance(a, float) and isinstance(b, float):
        return a == b or (math.isnan(a) and math.isnan(b))
    if isinstance(a, tuple) and isinstance(b, tuple):
        return len(a) == len(b) and all(
            _aggregate_equal(x, y) for x, y in zip(a, b, strict=True)
        )
    if dataclasses.is_dataclass(a) and dataclasses.is_dataclass(b) and type(a) is type(b):
        return all(
            _aggregate_equal(getattr(a, field.name), getattr(b, field.name))
            for field in dataclasses.fields(a)
        )
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        return a.keys() == b.keys() and all(
            _aggregate_equal(a[key], b[key]) for key in a.keys()
        )
    return a == b


def _raise_if_aggregate_mismatch(
    gate_label: str, candidate_id: str, fresh: Any, supplied: Any
) -> None:
    """ONE shared helper (change `gate-aggregate-trust-hardening`,
    Fix 6) for all three robustness gates' own `_validate_*_
    aggregates()` guards: compares `fresh` (the guard's own recompute/
    re-run) against `supplied` (the caller-supplied result) field by
    field, in `dataclasses.fields(fresh)` declared order, using the
    NaN-aware `_aggregate_equal()` above, and raises
    `AggregateMismatchError` naming `gate_label`, the FIRST mismatching
    field, and both values, on the first field that disagrees. Returns
    normally (no mutation, no side effect) if every field agrees --
    including a field where BOTH `fresh` and `supplied` carry `NaN`,
    which is no longer misreported as a mismatch (Fix 2). Centralizes
    what was previously triplicated, byte-for-byte, across
    `montecarlo_gate._validate_monte_carlo_aggregates()`,
    `walk_forward_gate._validate_walk_forward_aggregates()`, and
    `sensitivity_gate._validate_sensitivity_aggregates()`.

    `type(fresh) is type(supplied)` is checked FIRST (defense-in-depth,
    resilience hardening round): the nested-dataclass branch inside
    `_aggregate_equal()` already enforces this type identity for
    dataclass fields nested inside `fresh`/`supplied`, but until now
    the top-level pair itself was never checked, and fields were
    iterated from `dataclasses.fields(supplied)` -- the caller-supplied,
    untrusted side. A `supplied` of a different dataclass type that
    happens to carry a matching SUBSET of field names could therefore
    slip through unexamined extra/renamed fields. Both are fixed here:
    a type mismatch is itself reported as an `AggregateMismatchError`,
    and fields are now enumerated from `dataclasses.fields(fresh)` --
    the guard's own trusted recompute -- instead. Every current caller
    passes a `fresh`/`supplied` pair of the SAME dataclass type, so
    this is unobservable from any existing gate; it only rejects a
    hypothetical type-mismatched pair that was never reachable before."""
    if type(fresh) is not type(supplied):
        raise AggregateMismatchError(
            f"{gate_label} aggregate-consistency guard: candidate "
            f"{candidate_id!r}'s supplied result type does not match the "
            f"recompute's type -- recomputed={type(fresh).__name__}, "
            f"supplied={type(supplied).__name__}"
        )
    for field in dataclasses.fields(fresh):
        fresh_value = getattr(fresh, field.name)
        supplied_value = getattr(supplied, field.name)
        if not _aggregate_equal(fresh_value, supplied_value):
            raise AggregateMismatchError(
                f"{gate_label} aggregate-consistency guard: candidate "
                f"{candidate_id!r}'s supplied result does not match the "
                f"recompute -- first mismatching field {field.name!r}: "
                f"recomputed={fresh_value!r}, supplied={supplied_value!r}"
            )
