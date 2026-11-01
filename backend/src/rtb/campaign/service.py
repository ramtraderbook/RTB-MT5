"""The OOS write-once service -- the "one look" (task 5.2, change
`phase-4-campaign-state-machine`, PR3, the load-bearing invariant
slice).

`record_oos_result()` is the SINGLE entry point through which a
candidate may enter `OUT_OF_SAMPLE_PASSED` -- `rtb.campaign.machine`'s
`transition()` unconditionally refuses that state (guard 2, PR2) for
every source and every caller. This function runs in ONE transaction:

  1. Insert the `oos_results` row (the locked-OOS evaluation, at most
     one per campaign, ever -- enforced independently by migration
     002's `UNIQUE(campaign_id)` + `oos_results_one_per_campaign`
     trigger).
  2. Advance the candidate's `state` (`OUT_OF_SAMPLE_PASSED` on pass,
     `CANDIDATE_REJECTED` on fail).
  3. Append the `transition_log` audit row(s) for that candidate
     transition.
  4. On fail ONLY: also reject the campaign
     (`UPDATE campaigns SET state = 'CAMPAIGN_REJECTED'`) and append
     ONE more audit row for that campaign-level event (spec
     `campaign-state-machine`, requirement "Pre-OOS Failures Are
     Per-Candidate; Post-OOS-Touch Failures Reject the Campaign").

All of the above lands in ONE explicit `with transaction(conn):` block
(change `phase-4b-resilience-hardening`, WU-1, spec
`storage-transactions`): every statement runs inside it, and a failure
at ANY point rolls back everything already written by this call --
never an orphaned `oos_results` row with no matching candidate/campaign
state change. This function deliberately does NOT call the storage layer's private
`OOSResultRepository._record()` (which commits immediately after its
own `INSERT`) -- using it here would split the oos_results write into
its own separate transaction, ahead of the candidate/campaign state
changes, breaking the "one look, one transaction" guarantee this module
exists to provide. `record_oos_result()` (this function) is the ONLY
sanctioned, public way to record the campaign's one look (Judgment Day
fix, change `phase-4-campaign-state-machine`): `OOSResultRepository`'s
own insert primitive is private and not exported from `rtb.storage`'s
public `__all__`.

Guard order (mirrors `rtb.campaign.machine.transition()`'s guard order,
task 3.3, for the same fail-closed discipline):

  1. Campaign must be `ACTIVE` -- else `CampaignClosedError`.
  2. OOS lock -- refuse a second look, service-level pre-check on top
     of the DB-level `UNIQUE`/trigger enforcement below -- else
     `OOSWriteOnceViolationError`.
  3. Campaign limits -- `rtb.campaign.limits.enforce_campaign_limits()`
     (task 4.3's "every service entry" wiring; a violation rejects the
     campaign and logs one audit row, in the same transaction as that
     rejection, before this function raises
     `CampaignLimitExceededError` -- the OOS look itself never
     happens).
  4. Candidate must be `OPTIMIZED` -- the only legal source state for
     `OUT_OF_SAMPLE_PASSED` in `rtb.campaign.states.CANDIDATE_TRANSITIONS`
     -- else `IllegalTransitionError`.
  5. Candidate must belong to `campaign` -- `candidate.campaign_id ==
     campaign.id` -- else `CandidateOwnershipError` (change
     `phase-4b-resilience-hardening`, WU-4, folded-in Phase 4 Judgment
     Day residual #2, Engram `rtb-mt5/phase4-judgment-day`). Added LAST,
     after guards 1-4, so the existing guard-order error precedence for
     every other case (closed campaign, write-once lock, limits,
     candidate state) is untouched -- this guard only ever fires for a
     genuine cross-campaign candidate/campaign pairing, which previously
     surfaced only as a raw `sqlite3.IntegrityError` from the
     `oos_results` INSERT (migration 003's
     `oos_results_insert_requires_owned_optimized_candidate` trigger
     closes the same fabrication independently at the DB layer, even for
     raw SQL that bypasses this guard entirely).

On any guard failure: no mutation of any kind (no `INSERT`, no
`UPDATE`) is ever issued on `conn`.

`guard_candidate_generation_allowed()` and `guard_candidate_mutable()`
are the two companion guards spec `oos-write-once-lock` requires for
callers OUTSIDE this module (PR4's generation/optimization
orchestrator):

- `guard_candidate_generation_allowed(conn, campaign)`: raises
  `CampaignClosedError` if the campaign is not `ACTIVE`, OR if its OOS
  is already locked (an `oos_results` row exists) -- "OOS locked" is a
  DERIVED closure (there is no persisted `OOS_CLOSED` campaign state,
  design decision "OOS-lock source of truth"), so this is a distinct
  check from guard 1 above, which only looks at the persisted `state`
  column. PR1's `CandidateRepository.create()` and migration 002's
  `candidates_no_insert_after_campaign_oos` trigger enforce the same
  invariant independently, even for a caller that skips this guard
  entirely or bypasses the repository with raw SQL.
- `guard_candidate_mutable(conn, candidate)`: raises
  `OOSWriteOnceViolationError` if `candidate` already has a recorded
  `oos_results` row -- for any caller about to re-optimize or
  re-parameterize an already-evaluated candidate. Migration 002's
  `candidates_freeze_after_campaign_oos` trigger enforces the same
  invariant independently, even against raw SQL that never calls this
  function.

Restart-proof by construction: every guard above reads `conn` fresh on
every call (`OOSResultRepository.locked()`, `SELECT ... WHERE
candidate_id = ?`) -- there is no cached flag anywhere in this module,
so a brand-new connection to an existing database file (a process
restart between optimization and OOS evaluation) sees the identical,
correct answer (spec `oos-write-once-lock`, scenario "process restart
between optimization and OOS evaluation").
"""

from __future__ import annotations

import json
import sqlite3

from rtb.campaign.errors import (
    BacktestLineageMismatchError,
    CampaignClosedError,
    CandidateOwnershipError,
    IllegalTransitionError,
    OOSWriteOnceViolationError,
    StaleCandidateStateError,
)
from rtb.campaign.limits import CampaignUsage, enforce_campaign_limits
from rtb.campaign.states import CampaignState, CandidateState
from rtb.causality.precondition import require_oos_causality_precondition
from rtb.oos_metrics import raw_backtest_metrics_json
from rtb.storage.campaigns import (
    Campaign,
    Candidate,
    OOSResult,
    OOSResultRepository,
    TransitionLogRepository,
)
from rtb.storage.db import transaction
from rtb.storage.operator_job_oos import bind_current_operator_job_oos

__all__ = [
    "guard_candidate_generation_allowed",
    "guard_candidate_mutable",
    "record_oos_result",
]


def _envelope_verdict(metrics_json: str) -> object:
    """The professional promotion verdict carried by an OOS envelope, if any.

    Legacy raw-metric payloads carry none; they keep their existing path.
    """
    try:
        envelope = json.loads(metrics_json)
    except (TypeError, ValueError):
        return None
    if not isinstance(envelope, dict) or not isinstance(envelope.get("oos_promotion"), dict):
        return None
    return envelope["oos_promotion"].get("verdict")


def record_oos_result(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    usage: CampaignUsage,
    passed: bool,
    backtest_id: int | None,
    metrics_json: str,
    now_utc: str,
    reason: str = "",
    limits_already_checked: bool = False,
    positive_inconclusive: bool = False,
) -> tuple[Candidate, OOSResult]:
    """Record the ONE locked-OOS evaluation `campaign` will ever have,
    for `candidate` (which MUST be `OPTIMIZED`), and advance its state
    accordingly. Returns `(updated_candidate, oos_result)` on success.

    Fail-closed on every guard -- see the module docstring for the
    exact guard order and the single-transaction write sequence. This
    is the ONLY function in `rtb.campaign` that may write
    `OUT_OF_SAMPLE_PASSED`.
    """
    if CampaignState(campaign.state) is not CampaignState.ACTIVE:
        raise CampaignClosedError(
            f"campaign {campaign.campaign_id!r} is {campaign.state!r}, not ACTIVE: "
            "no OOS evaluation accepted"
        )

    if OOSResultRepository(conn).locked(campaign.id):
        raise OOSWriteOnceViolationError(
            f"campaign {campaign.campaign_id!r} already has a recorded oos_results row: "
            "the locked out-of-sample window may be evaluated at most once per campaign"
        )

    if limits_already_checked:
        if not conn.in_transaction:
            raise RuntimeError(
                "prechecked OOS limits are valid only inside an owning transaction"
            )
    else:
        enforce_campaign_limits(conn, campaign=campaign, usage=usage, now_utc=now_utc)

    current = CandidateState(candidate.state)
    if current is not CandidateState.OPTIMIZED:
        raise IllegalTransitionError(
            f"candidate {candidate.candidate_id!r} is {current.value!r}, not OPTIMIZED: "
            "only an OPTIMIZED candidate may be evaluated against the locked OOS window"
        )

    if candidate.campaign_id != campaign.id:
        raise CandidateOwnershipError(
            f"candidate {candidate.candidate_id!r} belongs to campaign row id "
            f"{candidate.campaign_id!r}, not campaign {campaign.campaign_id!r} "
            f"(row id {campaign.id!r}): OOS evaluation refused"
        )

    require_oos_causality_precondition(
        conn,
        campaign_id=campaign.id,
        candidate_id=candidate.id,
        candidate_key=candidate.candidate_id,
    )

    if positive_inconclusive:
        if passed:
            raise ValueError("positive inconclusive OOS result cannot pass")
        raw_backtest_metrics_json(metrics_json)
        envelope = json.loads(metrics_json)
        promotion = envelope.get("oos_promotion", {})
        if (
            promotion.get("verdict") != "POSITIVE_INCONCLUSIVE"
            or promotion.get("failing_conditions") != ["significance_crosses_breakeven"]
            or promotion.get("policy", {}).get("version") != 4
            or promotion.get("significance", {}).get("verdict") != "crosses"
            or promotion.get("significance", {}).get("normal_approximation_adequate") is not True
            or not isinstance(
                envelope.get("raw_backtest_metrics", {}).get("total_net_profit"), (int, float)
            )
            or isinstance(envelope["raw_backtest_metrics"]["total_net_profit"], bool)
            or envelope["raw_backtest_metrics"]["total_net_profit"] <= 0
        ):
            raise ValueError("invalid positive inconclusive OOS decision evidence")
        from rtb.storage.oos_promotion import OOSPromotionPolicyRepository

        pin = OOSPromotionPolicyRepository(conn).get(campaign.id)
        if pin is None or pin.policy is None or pin.policy.version != 4:
            raise ValueError(
                "positive inconclusive OOS requires a campaign pinned to professional "
                "OOS promotion v4"
            )
        target = CandidateState.CANDIDATE_POSITIVE_INCONCLUSIVE
    else:
        if _envelope_verdict(metrics_json) == "POSITIVE_INCONCLUSIVE":
            raise ValueError(
                "a POSITIVE_INCONCLUSIVE OOS decision must be recorded with "
                "positive_inconclusive=True"
            )
        target = (
            CandidateState.OUT_OF_SAMPLE_PASSED if passed else CandidateState.CANDIDATE_REJECTED
        )

    # Everything below is ONE atomic unit (change `phase-4b-resilience-hardening`,
    # WU-1, spec `oos-write-once-lock`, requirement "recording ... is now
    # atomic; mid-sequence failure rolls back completely, no orphaned
    # oos_results row"): a failure at ANY point after the `oos_results`
    # INSERT (e.g. the candidate `UPDATE`, or either `transition_log`
    # append) rolls back the INSERT too — an orphaned oos_results row can
    # no longer permanently lock a campaign's OOS after a mid-sequence
    # crash. The INSERT-before-UPDATE ORDER is preserved byte-for-byte
    # (JD-approved semantics, see module docstring): the oos_results row
    # is still written FIRST, while the candidate is still OPTIMIZED, so
    # migration 002's `candidates_oos_passed_requires_passed_result`
    # BEFORE UPDATE trigger still sees the same-transaction passed=1 row
    # when the candidate UPDATE below runs — `transaction()`'s nesting
    # awareness changes nothing about statement order or visibility
    # within one transaction, only how the whole sequence commits/rolls
    # back as a unit.
    with transaction(conn):
        try:
            cursor = conn.execute(
                "INSERT INTO oos_results "
                "(campaign_id, candidate_id, backtest_id, passed, metrics_json, "
                "recorded_at_utc) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    campaign.id,
                    candidate.id,
                    backtest_id,
                    int(bool(passed)),
                    metrics_json,
                    now_utc,
                ),
            )
        except sqlite3.IntegrityError as exc:
            # The oos_results INSERT can be DB-aborted by several distinct guards
            # under a race that slipped past the Python pre-checks (all of which read
            # possibly-stale snapshots). Re-read live state so the correctly-typed
            # error is raised instead of blanket-labelling everything write-once.
            live_campaign = conn.execute(
                "SELECT state FROM campaigns WHERE id = ?", (campaign.id,)
            ).fetchone()
            if live_campaign is not None and live_campaign[0] != CampaignState.ACTIVE.value:
                raise CampaignClosedError(
                    f"campaign {campaign.campaign_id!r} is {live_campaign[0]!r}, not ACTIVE "
                    f"(concurrently closed before the OOS insert committed): "
                    "no OOS evaluation accepted"
                ) from exc
            if OOSResultRepository(conn).locked(campaign.id):
                raise OOSWriteOnceViolationError(
                    f"campaign {campaign.campaign_id!r} already has a recorded oos_results row "
                    f"(write-once race): {exc}"
                ) from exc
            dispatch_owner = conn.execute(
                "SELECT candidate_id FROM oos_dispatch_owners WHERE campaign_id=?",
                (campaign.id,),
            ).fetchone()
            if dispatch_owner is not None and int(dispatch_owner[0]) != candidate.id:
                raise OOSWriteOnceViolationError(
                    f"campaign {campaign.campaign_id!r} already reserved its OOS dispatch"
                ) from exc
            live_candidate = conn.execute(
                "SELECT state FROM candidates WHERE id = ? AND campaign_id = ?",
                (candidate.id, campaign.id),
            ).fetchone()
            if live_candidate is None or live_candidate[0] != CandidateState.OPTIMIZED.value:
                raise StaleCandidateStateError(
                    f"candidate {candidate.candidate_id!r} is no longer OPTIMIZED-and-owned by "
                    f"campaign {campaign.campaign_id!r} (concurrent modification, migration-003 "
                    f"insert-origin guard): OOS recording refused"
                ) from exc
            # F-B (migration-014 provenance guard): the campaign is ACTIVE,
            # no oos row exists, and the candidate is still OPTIMIZED-and-
            # owned -- the exact preconditions under which the ONLY remaining
            # abort source is `oos_results_backtest_matches_candidate_lineage`
            # (a caller-supplied `backtest_id` whose backtest was produced
            # under a strategy other than the candidate's own lineage). Re-read
            # both identities and re-raise as a typed error, so this new abort
            # path keeps the service's typed-error discipline instead of
            # leaking a raw sqlite3.IntegrityError.
            if backtest_id is not None:
                identity_row = conn.execute(
                    "SELECT (SELECT strategy_id FROM backtests WHERE id = ?), "
                    "(SELECT lineage_strategy_id FROM candidates WHERE id = ?)",
                    (backtest_id, candidate.id),
                ).fetchone()
                bt_strategy_id = identity_row[0] if identity_row is not None else None
                lineage_strategy_id = identity_row[1] if identity_row is not None else None
                if (
                    bt_strategy_id is not None
                    and lineage_strategy_id is not None
                    and bt_strategy_id != lineage_strategy_id
                ):
                    raise BacktestLineageMismatchError(
                        f"candidate {candidate.candidate_id!r}'s OOS backtest_id {backtest_id!r} "
                        f"references strategy {bt_strategy_id!r}, not the candidate's lineage "
                        f"strategy {lineage_strategy_id!r} (migration-014 provenance guard): "
                        "OOS recording refused"
                    ) from exc
            raise

        oos_result = OOSResult(
            id=cursor.lastrowid,
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            backtest_id=backtest_id,
            passed=bool(passed),
            metrics_json=metrics_json,
            recorded_at_utc=now_utc,
        )
        bind_current_operator_job_oos(conn, campaign, candidate, oos_result.id, now_utc)

        candidate_update = conn.execute(
            "UPDATE candidates SET state = ? WHERE id = ? AND state = ? AND campaign_id = ?",
            (target.value, candidate.id, current.value, campaign.id),
        )
        if candidate_update.rowcount != 1:
            raise StaleCandidateStateError(
                f"candidate {candidate.candidate_id!r} was not in expected state "
                f"{current.value!r} owned by campaign {campaign.campaign_id!r} at OOS "
                "write time (concurrent modification or ownership mismatch): OOS recording refused"
            )

        if passed or positive_inconclusive:
            TransitionLogRepository(conn).append(
                campaign_id=campaign.id,
                candidate_id=candidate.id,
                from_state=current.value,
                to_state=target.value,
                reason=reason or (
                    "oos:positive-inconclusive" if positive_inconclusive else "oos:passed"
                ),
                occurred_at_utc=now_utc,
            )
        else:
            conn.execute(
                "INSERT INTO transition_log "
                "(campaign_id, candidate_id, from_state, to_state, reason, occurred_at_utc) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    campaign.id,
                    candidate.id,
                    current.value,
                    target.value,
                    reason or "oos:failed",
                    now_utc,
                ),
            )
            conn.execute(
                "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
            )
            TransitionLogRepository(conn).append(
                campaign_id=campaign.id,
                candidate_id=None,
                from_state=campaign.state,
                to_state="CAMPAIGN_REJECTED",
                reason="oos:failed",
                occurred_at_utc=now_utc,
            )

    updated_candidate = Candidate(
        id=candidate.id,
        campaign_id=candidate.campaign_id,
        candidate_id=candidate.candidate_id,
        state=target.value,
        params_json=candidate.params_json,
        lineage_strategy_id=candidate.lineage_strategy_id,
        generation=candidate.generation,
        optimization_passes=candidate.optimization_passes,
        parameter_count=candidate.parameter_count,
        complexity_score=candidate.complexity_score,
        created_at_utc=candidate.created_at_utc,
    )
    return updated_candidate, oos_result


def guard_candidate_generation_allowed(conn: sqlite3.Connection, campaign: Campaign) -> None:
    """Raise `CampaignClosedError` if `campaign` is not open for new
    candidate generation: either its `state` is not `ACTIVE`, or its
    OOS is already locked (an `oos_results` row exists -- a DERIVED
    closure, never a persisted state). No-op (returns normally) when
    generation is allowed. Callers (PR4's generation/optimization
    orchestrator) MUST call this before creating a new candidate row;
    `CandidateRepository.create()` and migration 002's
    `candidates_no_insert_after_campaign_oos` trigger enforce the same
    invariant independently even if a caller skips this guard."""
    if CampaignState(campaign.state) is not CampaignState.ACTIVE:
        raise CampaignClosedError(
            f"campaign {campaign.campaign_id!r} is {campaign.state!r}, not ACTIVE: "
            "no new candidates may be generated"
        )
    if OOSResultRepository(conn).locked(campaign.id):
        raise CampaignClosedError(
            f"campaign {campaign.campaign_id!r} OOS is locked (oos_results row exists): "
            "no new candidates may be generated, regardless of pass/fail"
        )


def guard_candidate_mutable(conn: sqlite3.Connection, candidate: Candidate) -> None:
    """Raise `OOSWriteOnceViolationError` if `candidate` already has a
    recorded OOS result -- for any caller about to re-optimize or
    re-parameterize it. No-op (returns normally) when the candidate is
    still mutable. Migration 002's `candidates_freeze_after_campaign_oos`
    trigger enforces the same invariant independently, even against raw
    SQL that never calls this function."""
    row = conn.execute(
        "SELECT 1 FROM oos_results WHERE candidate_id = ?", (candidate.id,)
    ).fetchone()
    if row is not None:
        raise OOSWriteOnceViolationError(
            f"candidate {candidate.candidate_id!r} already has a recorded oos_results row: "
            "it is immutable"
        )
