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
  defense-in-depth guard (change `campaign-walk-forward`, Judgment Day
  hardening round) when a `WalkForwardResult`'s fold windows fall
  outside the campaign's own persisted `[train_start_utc,
  oos_start_utc)` bounds -- a wrong `oos_start` at fold-generation time
  must never be allowed to persist OOS-crossing evidence as a passing
  walk-forward evaluation. Pure, no DB access, no mutation performed;
  mirrors `CandidateOwnershipError`'s fail-before-any-write shape.
- `SensitivityEvidenceError`: raised by
  `rtb.campaign.sensitivity_gate.evaluate_sensitivity_gate()`'s
  defense-in-depth guard (change `campaign-sensitivity`, Phase 5 FINAL
  slice) when a `SensitivityResult`'s `base_params` do not match the
  candidate's own persisted `params_json`, no baseline grid point is
  present, `grid_points`/`point_results` do not correspond one-to-one,
  or the supplied evaluation window falls outside the campaign's own
  persisted `[train_start_utc, oos_start_utc)` bounds -- a grid computed
  around a DIFFERENT candidate's optimum, or over a window that touches
  the locked OOS range, must never be allowed to persist as a passing
  sensitivity evaluation. Pure, no DB access, no mutation performed;
  mirrors `FoldConfinementError`'s shape exactly.
"""

from __future__ import annotations

__all__ = [
    "CampaignClosedError",
    "CampaignError",
    "CampaignLimitExceededError",
    "CandidateOwnershipError",
    "FoldConfinementError",
    "IllegalTransitionError",
    "MissingLimitsError",
    "OOSWriteOnceViolationError",
    "SensitivityEvidenceError",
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
    not be parsed as a contractually-UTC date — no mutation performed."""


class SensitivityEvidenceError(CampaignError):
    """`evaluate_sensitivity_gate()`'s cross-validation guard: a
    caller-supplied `SensitivityResult`'s `base_params` do not match the
    candidate's own persisted `params_json`, no baseline grid point is
    present, `grid_points`/`point_results` do not correspond one-to-one,
    the supplied evaluation window falls outside the campaign's own
    persisted `[train_start_utc, oos_start_utc)` bounds, or one of those
    bound/date strings could not be parsed as a contractually-UTC date
    — no mutation performed."""
