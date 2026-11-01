"""The candidate state machine core (task 3.3, change
`phase-4-campaign-state-machine`, PR2).

`transition()` is fail-closed: any guard failure raises WITHOUT issuing
any `UPDATE`/`INSERT` on `conn` -- the candidate's `state` and
`transition_log` are only ever touched after every guard has passed.
Guard order (design decision "Guard order in machine.transition"),
evaluated in this exact sequence:

  1. Campaign must be `ACTIVE` -- else `CampaignClosedError`.
  2. OOS lock -- `target_state` must not be `OUT_OF_SAMPLE_PASSED` --
     else `OOSWriteOnceViolationError`. That state is writable ONLY via
     `rtb.campaign.service.record_oos_result()` (PR3, the one-look OOS
     service); this generic function refuses it unconditionally,
     regardless of what `rtb.campaign.states.CANDIDATE_TRANSITIONS`
     says about the edge's shape.
  2.5. Approval freeze lock (change `phase-6-approved-package-freezing`)
     -- `target_state` must not be `APPROVED_FOR_DEMO` -- else
     `ApprovalFreezeViolationError`. That state is writable ONLY via
     `rtb.campaign.approval_gate.freeze_approved_package()` (the
     evidence-completeness-gated freeze gate); this generic function
     refuses it unconditionally too, mirroring guard 2's OOS-lock shape
     exactly.
  2.6-2.8. Robustness-gate write-once locks (change
     `state-machine-structural-hardening`) -- `target_state` must not be
     `WALK_FORWARD_PASSED`, `SENSITIVITY_PASSED`, or `MONTE_CARLO_PASSED`
     -- else `RobustnessGateWriteOnceViolationError`. Each of those three
     states is writable ONLY via its own sanctioned gate --
     `rtb.campaign.walk_forward_gate.evaluate_walk_forward_gate()`,
     `rtb.campaign.sensitivity_gate.evaluate_sensitivity_gate()`, and
     `rtb.campaign.montecarlo_gate.evaluate_monte_carlo_gate()`
     respectively -- this generic function refuses all three
     unconditionally too, mirroring guards 2 and 2.5's exact shape.
  2.9. OPTIMIZED write-once lock (change
     `phase-9b-candidate-optimization`) -- `target_state` must not be
     `OPTIMIZED` -- else `RobustnessGateWriteOnceViolationError`, sharing
     the same error type as guards 2.6-2.8 (one shared error across all
     four gate-owned targets). `OPTIMIZED` is writable ONLY via
     `rtb.campaign.optimization_gate.evaluate_optimization_gate()` --
     this generic function refuses it unconditionally too, mirroring
     guards 2.6-2.8's exact shape. UNLIKE guards 2.6-2.8, this refusal
     ALSO covers the `OPTIMIZED -> OPTIMIZED` self-loop (a later
     optimization pass on an already-`OPTIMIZED` candidate): that
     self-loop edge is real (`rtb.campaign.states.CANDIDATE_TRANSITIONS`
     lists it), but it too must go through the gate's own guarded
     insert-before-update, pass-count-enforced write, never through this
     generic function -- so this check is on `target_state` alone, with
     no exception for `current == target`.
  3. Campaign limits -- `rtb.campaign.limits.enforce_campaign_limits()`.
     A violation rejects the campaign and logs one audit row (in the
     SAME transaction as that rejection) BEFORE this function raises
     `CampaignLimitExceededError` -- the originally-requested candidate
     transition never happens either way.
  4. Transition table lookup -- `target_state` must be in
     `CANDIDATE_TRANSITIONS[candidate.state]` -- else
     `IllegalTransitionError`. Absent-from-table covers illegal edges,
     skips, backward moves, and any transition attempted from either
     terminal state (`APPROVED_FOR_DEMO`, `CANDIDATE_REJECTED`), since
     both map to an empty `frozenset`.
  5. Candidate ownership (Phase 4 multi-agent Judgment Day hardening,
     finding F1) -- `candidate.campaign_id` must equal `campaign.id` --
     else `CandidateOwnershipError`. Placed LAST, after the transition-
     table lookup, mirroring `rtb.campaign.service.record_oos_result()`'s
     own guard-5 ownership check (added last there for the identical
     reason: existing guard-order error precedence for every other case
     stays untouched). `rtb.campaign.pipeline`'s writers delegate to this
     function, so they are covered automatically.

On success: one compare-and-swap `UPDATE candidates SET state = ? WHERE
id = ? AND state = ? AND campaign_id = ?` (Phase 4 multi-agent Judgment
Day hardening, finding F2; `AND campaign_id = ?` added for JD R2 finding
G2) and one `transition_log` append, both inside ONE `with
transaction(conn):` block (change `phase-4b-resilience-hardening`,
WU-1). The `WHERE ... AND state = ? AND campaign_id = ?` clause
re-checks BOTH the candidate's on-disk state AND its on-disk ownership
at write time against the snapshot this call was given -- guard 5 above
trusts the caller's `Candidate` dataclass, so a forged/stale snapshot
whose `campaign_id` field was set to match `campaign.id` while `id`
actually belongs to a different campaign's row would otherwise bypass
guard 5 entirely; the CAS closes that at the write itself. If a
concurrent writer already changed the candidate's state, or the row's
real `campaign_id` does not match (`cursor.rowcount != 1`), this raises
`StaleCandidateStateError` instead of silently overwriting a row neither
caller observed. Migration-012's `candidates_state_change_requires_
active_campaign` trigger (JD R2 finding G4) can also abort this same
UPDATE with `sqlite3.IntegrityError` when the campaign was concurrently
closed after guard 1 read its (now-stale) `ACTIVE` snapshot; that case is
re-typed to `CampaignClosedError` by re-reading the campaign's live
state, mirroring `record_oos_result()`'s own race-retyping. A failure
here, or on the log append, rolls back the whole transaction, never
leaving a torn/partial transition.

`now_utc` and `reason` are ALWAYS caller-supplied -- this module never
reads a wall clock or a random source, so identical inputs always
yield an identical outcome and identical log content (task 3.4,
determinism).

There is deliberately no `CandidateRepository`/`CampaignRepository`
method for updating `state` (see `rtb.storage.campaigns` module
docstring: those repositories only expose `create`/`get`, immutable by
omission everywhere else) -- `transition()` issues its own
parameterized `UPDATE` directly, because validating and applying a
transition is this package's job, not the storage layer's.
"""

from __future__ import annotations

import dataclasses
import sqlite3

from rtb.campaign.errors import (
    ApprovalFreezeViolationError,
    CampaignClosedError,
    CandidateOwnershipError,
    IllegalTransitionError,
    OOSWriteOnceViolationError,
    RobustnessGateWriteOnceViolationError,
    StaleCandidateStateError,
)
from rtb.campaign.limits import CampaignUsage, enforce_campaign_limits
from rtb.campaign.states import CANDIDATE_TRANSITIONS, CampaignState, CandidateState
from rtb.storage.campaigns import Campaign, Candidate, TransitionLogRepository
from rtb.storage.db import transaction

__all__ = ["transition"]


def transition(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    target_state: CandidateState | str,
    now_utc: str,
    usage: CampaignUsage,
    reason: str = "",
) -> Candidate:
    """Attempt one candidate state transition, fail-closed. Returns an
    updated `Candidate` (same identity fields, new `state`) on success.
    Raises without any mutation on any guard failure -- see the module
    docstring for the exact guard order."""
    target = CandidateState(target_state)
    current = CandidateState(candidate.state)

    if CampaignState(campaign.state) is not CampaignState.ACTIVE:
        raise CampaignClosedError(
            f"campaign {campaign.campaign_id!r} is {campaign.state!r}, not ACTIVE: "
            "no further transitions accepted"
        )

    if target is CandidateState.CANDIDATE_POSITIVE_INCONCLUSIVE:
        raise OOSWriteOnceViolationError(
            "CANDIDATE_POSITIVE_INCONCLUSIVE may only be entered via "
            "rtb.campaign.service.record_oos_result()"
        )

    if target is CandidateState.OUT_OF_SAMPLE_PASSED:
        raise OOSWriteOnceViolationError(
            "OUT_OF_SAMPLE_PASSED may only be entered via "
            "rtb.campaign.service.record_oos_result() -- never through "
            "rtb.campaign.machine.transition()"
        )

    if target is CandidateState.APPROVED_FOR_DEMO:
        raise ApprovalFreezeViolationError(
            "APPROVED_FOR_DEMO may only be entered via "
            "rtb.campaign.approval_gate.freeze_approved_package() -- never "
            "through rtb.campaign.machine.transition()"
        )

    if target is CandidateState.WALK_FORWARD_PASSED:
        raise RobustnessGateWriteOnceViolationError(
            "WALK_FORWARD_PASSED may only be entered via "
            "rtb.campaign.walk_forward_gate.evaluate_walk_forward_gate() -- "
            "never through rtb.campaign.machine.transition()"
        )

    if target is CandidateState.SENSITIVITY_PASSED:
        raise RobustnessGateWriteOnceViolationError(
            "SENSITIVITY_PASSED may only be entered via "
            "rtb.campaign.sensitivity_gate.evaluate_sensitivity_gate() -- "
            "never through rtb.campaign.machine.transition()"
        )

    if target is CandidateState.MONTE_CARLO_PASSED:
        raise RobustnessGateWriteOnceViolationError(
            "MONTE_CARLO_PASSED may only be entered via "
            "rtb.campaign.montecarlo_gate.evaluate_monte_carlo_gate() -- "
            "never through rtb.campaign.machine.transition()"
        )

    if target is CandidateState.OPTIMIZED:
        raise RobustnessGateWriteOnceViolationError(
            "OPTIMIZED may only be entered via "
            "rtb.campaign.optimization_gate.evaluate_optimization_gate() -- "
            "never through rtb.campaign.machine.transition(), including the "
            "OPTIMIZED -> OPTIMIZED self-loop"
        )

    enforce_campaign_limits(conn, campaign=campaign, usage=usage, now_utc=now_utc)

    legal_targets = CANDIDATE_TRANSITIONS[current]
    if target not in legal_targets:
        raise IllegalTransitionError(
            f"{current.value} -> {target.value} is not a legal candidate transition "
            f"(legal targets from {current.value}: "
            f"{sorted(s.value for s in legal_targets) or 'none (terminal state)'})"
        )

    if candidate.campaign_id != campaign.id:
        raise CandidateOwnershipError(
            f"candidate {candidate.candidate_id!r} belongs to campaign row id "
            f"{candidate.campaign_id!r}, not campaign {campaign.campaign_id!r} "
            f"(row id {campaign.id!r}): transition refused"
        )

    with transaction(conn):
        try:
            cursor = conn.execute(
                "UPDATE candidates SET state = ? WHERE id = ? AND state = ? AND campaign_id = ?",
                (target.value, candidate.id, current.value, campaign.id),
            )
        except sqlite3.IntegrityError as exc:
            # migration-012 candidates_state_change_requires_active_campaign can abort
            # this UPDATE when the campaign was concurrently closed after guard 1 read
            # the caller's (now-stale) ACTIVE snapshot. Type it correctly.
            live = conn.execute(
                "SELECT state FROM campaigns WHERE id = ?", (campaign.id,)
            ).fetchone()
            if live is not None and live[0] != CampaignState.ACTIVE.value:
                raise CampaignClosedError(
                    f"campaign {campaign.campaign_id!r} is {live[0]!r}, not ACTIVE "
                    f"(concurrently closed before the transition committed): "
                    "transition refused"
                ) from exc
            raise
        if cursor.rowcount != 1:
            raise StaleCandidateStateError(
                f"candidate {candidate.candidate_id!r} was not in expected state "
                f"{current.value!r} owned by campaign {campaign.campaign_id!r} at write "
                "time (concurrent modification or ownership mismatch): transition refused"
            )
        TransitionLogRepository(conn).append(
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            from_state=current.value,
            to_state=target.value,
            reason=reason,
            occurred_at_utc=now_utc,
        )

        # F-D: return a `Candidate` built from the freshly re-read,
        # persisted row -- the same one the CAS just advanced -- not from
        # the caller-supplied `candidate` snapshot with only `state`
        # swapped. Re-reading inside this same transaction (mirroring
        # `approval_gate.freeze_approved_package()`'s own fresh-row read)
        # removes the stale-caller-snapshot return shape: the returned
        # object always reflects persisted bytes for every non-state field,
        # never a possibly-divergent in-memory copy.
        candidate_row = conn.execute(
            "SELECT id, campaign_id, candidate_id, state, params_json, lineage_strategy_id, "
            "generation, optimization_passes, parameter_count, complexity_score, "
            "created_at_utc FROM candidates WHERE id = ?",
            (candidate.id,),
        ).fetchone()
        fresh_candidate = Candidate(*candidate_row)

    return dataclasses.replace(fresh_candidate, state=target.value)
