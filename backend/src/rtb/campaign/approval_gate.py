"""The approved-package freeze gate (Phase 6, change
`phase-6-approved-package-freezing`) -- structural mirror of
`rtb.campaign.sensitivity_gate`/`rtb.campaign.montecarlo_gate` (same
guard order shape, same single-transaction atomicity, same retry-safety
guarantee), adapted for the terminal
`MONTE_CARLO_PASSED -> APPROVED_FOR_DEMO` edge (spec
`approved-package-freezing`, requirement "Freeze Gate Is the Sole Path
to APPROVED_FOR_DEMO"). `rtb.campaign.machine.transition()` refuses this
target unconditionally (guard 2.5, mirroring the OOS lock) -- this
module is the ONLY sanctioned way to write `APPROVED_FOR_DEMO`.

Unlike the three statistical robustness gates, this gate is
EVIDENCE-COMPLETENESS-gated, not criterion-gated: it never computes a
pass/fail decision of its own -- it either finds all four upstream
evidence rows present and passing, and freezes, or it fails closed with
`IncompleteApprovalEvidenceError` and performs no mutation. There is
deliberately no reject/campaign-rejection branch (spec `campaign-state-
machine` delta, scenario "Missing freeze evidence fails closed without
rejecting the campaign") -- a missing-evidence failure leaves the
candidate exactly where it started, `MONTE_CARLO_PASSED`, and the
campaign untouched, unlike the three statistical gates' FAIL path.

`freeze_approved_package()`'s guard/write sequence, in order:

  0. Candidate-ownership guard: `candidate.campaign_id == campaign.id`
     -- else `CandidateOwnershipError`, no mutation (mirrors
     `montecarlo_gate`/`sensitivity_gate`'s own guard 0). PURE, no DB
     access.
  0.5. Identity guard (business-key layer): `candidate.lineage_strategy_
     id` MUST equal `strategy.strategy_id` (and not be `None`) -- else
     `IncompleteApprovalEvidenceError`, no mutation. PURE, no DB
     access. This pins only the strategy_id BUSINESS KEY, not the
     versioned identity (version/magic_number/symbol/timeframe): on its
     own it would still let a same-`strategy_id`-but-wrong-VERSION
     `strategy` bind a divergent identity into the manifest. The
     versioned identity is pinned separately, in step 2's evidence read
     (F1): when the OOS evidence is backtest-linked, that guard
     additionally requires `strategy`'s version/magic_number/symbol/
     timeframe to match the backtest the evidence was produced under.
     When the OOS evidence has NO backtest link, only this strategy_id
     business key is verified (documented residual limitation, same
     spirit as `hash_ea_source`'s own documented no-archival limitation).
     This is also a cheap, fail-fast pre-check on the caller-supplied
     `candidate` argument only -- it is NOT the authoritative
     strategy_id check; step 4(c.5) below re-verifies the same
     strategy_id condition against the freshly re-read row inside the
     transaction, immediately before the manifest is built, and it is
     THAT re-check which actually gates the freeze (Judgment Day
     round-2 Fix 2: a stale caller-supplied `candidate` could otherwise
     pass this pre-check while the persisted row's own lineage has
     since diverged).
  0.6. `code_sha256` format guard: `rtb.campaign.manifest.
     validate_code_sha256()` -- raises `ValueError` (a caller/config
     programming error, not an evidence-completeness failure, mirroring
     the sensitivity gate's own `ValueError` for an out-of-range
     trusted threshold) if `code_sha256` is not a 64-character
     lowercase hex sha256 digest. PURE, no DB access.
  1. Fail-loud guard: raises `RuntimeError` immediately -- before
     touching `conn` at all -- if `conn` is ALREADY inside an open
     transaction (mirrors `sensitivity_gate`/`walk_forward_gate`'s own
     guard 1; `montecarlo_gate`'s own fail-loud guard is numbered `0.5`
     there instead, since it has one fewer guard ahead of it -- same
     check, different position in that module's own guard order).
  2. Missing-evidence guard (`_validate_approval_evidence()`): reads all
     FOUR upstream evidence rows FRESH from `conn` -- OUTSIDE any
     transaction, so this read is never nested inside the atomic write
     block below -- and requires each to be present and `passed=1`; the
     `oos_results` row is additionally required to be bound to THIS
     candidate (`oos.candidate_id == candidate.id`), not merely the
     same campaign. Raises `IncompleteApprovalEvidenceError` on the
     FIRST missing/failed/mis-bound row, no mutation performed (spec
     `approved-package-freezing`, requirement "Missing-Evidence Guard
     Fails Closed"). This gate TRUSTS these rows once found present and
     passing -- it never re-runs the OOS/walk-forward/sensitivity/
     Monte-Carlo engines to re-verify their aggregates (spec
     requirement "Freeze Trusts Guarded Evidence Rows" -- that
     re-verification is each evidence row's own guarded writer's job,
     already done by the three robustness gates and
     `record_oos_result()`).
  3. `enforce_campaign_limits(conn, campaign=campaign, usage=usage,
     now_utc=now_utc)` -- a STANDALONE step, called OUTSIDE and BEFORE
     the atomic block in step 4, exactly like every other gate/service
     in this package (see any sibling module's docstring for the exact
     "why this never produces a two-transaction half-state" argument).
  4. ONE `with transaction(conn):` block does ALL of the following:
       a. Re-reads the campaign's current `state` fresh from `conn` and
          requires `ACTIVE` -- else `CampaignClosedError`, no mutation.
       b. Re-reads the candidate's FULL current row (not just `state`)
          fresh from `conn` and requires `state == MONTE_CARLO_PASSED`
          -- else `IllegalTransitionError`, no mutation.
       b.5. Re-verifies the strategy_id business-key guard (see step 0.5
          above) against THIS freshly re-read candidate row -- the same
          one the manifest is built from in step (d) below -- else
          `IncompleteApprovalEvidenceError`, no mutation (Judgment Day
          round-2 Fix 2). This is the AUTHORITATIVE strategy_id check;
          step 0.5's pre-check on the caller-supplied `candidate`
          argument is only a fail-fast convenience ahead of the
          transaction and evidence read. It re-checks only the
          strategy_id business key -- the versioned identity is pinned
          separately, once, in step 2's backtest-linked evidence read
          (F1), against the persisted OOS backtest rather than the
          candidate row.
       c. Looks up `(MONTE_CARLO_PASSED, APPROVED_FOR_DEMO)` in
          `rtb.campaign.states.CANDIDATE_TRANSITIONS` -- else
          `IllegalTransitionError`, no mutation.
       d. Builds the manifest (`rtb.campaign.manifest.build_manifest()`,
          pure) from `strategy`/`campaign`/`code_sha256`, the four
          evidence rows read in step 2, and the FRESH candidate row read
          in step (b) above -- NOT the caller-supplied `candidate`
          argument (Judgment Day fix: building from the caller's own
          in-memory object would trust a possibly stale/divergent copy
          of `params_json`/`generation`/`optimization_passes`/
          `parameter_count`/`complexity_score`/`lineage_strategy_id` for
          the crown-jewel frozen package; re-reading inside this same
          transaction, immediately before the build, removes that
          caller-trust TOCTOU -- the frozen identity always reflects
          persisted bytes). Canonicalizes the manifest
          (`canonical_manifest_json()`) and checksums it
          (`package_sha256()`).
       e. `ApprovedPackageRepository.insert()` -- THE ONE
          `approved_packages` row this candidate will ever have --
          inserted FIRST, BEFORE the candidate UPDATE below, so
          migration 007's structural lock trigger
          (`candidates_approved_for_demo_requires_package`) finds it
          already there (spec `approved-package-freezing`, scenario
          "The freeze gate satisfies the lock by inserting the package
          first").
       f. `UPDATE candidates SET state = 'APPROVED_FOR_DEMO'` -- a
          plain UPDATE, so migration-002's
          `candidates_oos_passed_requires_passed_result` BEFORE UPDATE
          trigger AND migration 007's own structural lock trigger both
          still fire (spec scenario "Migration-002 OOS-lock trigger
          still fires on the candidate UPDATE").
       g. Appends the candidate's `transition_log` audit row.

  There is NO reject/campaign-rejection branch anywhere in this module
  -- unlike `montecarlo_gate`/`sensitivity_gate`/`walk_forward_gate`,
  evidence-completeness failure (step 2) happens BEFORE the atomic
  block even opens, and once step 2 passes, the atomic block in step 4
  can only ever succeed or roll back entirely; there is no
  intermediate FAIL/reject write path.

Retry-safe by construction: every write in step 4 above lands in ONE
atomic unit -- a mid-write failure rolls back the `approved_packages`
insert, the candidate `UPDATE`, and the `transition_log` append
together; the candidate is left exactly where it started, still
`MONTE_CARLO_PASSED`, no orphaned package row, no orphaned audit row.
Calling this function again for the same candidate after such a failure
is always safe and simply re-runs the whole evaluation, INCLUDING the
step-3 limits check and the step-2 evidence re-read.

This module never mutates any of the four evidence tables
(`oos_results`, `walk_forward_results`, `sensitivity_results`,
`monte_carlo_results`) -- it only ever reads them (spec requirement
"OOS Write-Once Lock and Evidence Tables Preserved"), and never touches
the filesystem or an MT5 terminal (`code_sha256` is caller-precomputed,
via `rtb.campaign.manifest.hash_ea_source()`, BEFORE this function is
ever called) -- pure DB writes plus pure in-memory manifest
construction only.
"""

from __future__ import annotations

import dataclasses
import sqlite3
from datetime import UTC, datetime

from rtb.campaign.errors import (
    CampaignClosedError,
    CandidateOwnershipError,
    IllegalTransitionError,
    IncompleteApprovalEvidenceError,
    StaleCandidateStateError,
)
from rtb.campaign.limits import CampaignUsage, enforce_campaign_limits
from rtb.campaign.manifest import (
    build_manifest,
    canonical_manifest_json,
    package_sha256,
    validate_code_sha256,
)
from rtb.campaign.states import CANDIDATE_TRANSITIONS, CampaignState, CandidateState
from rtb.causality.precondition import require_oos_causality_precondition
from rtb.storage.campaigns import (
    ApprovedPackageRecord,
    ApprovedPackageRepository,
    Campaign,
    Candidate,
    MonteCarloResultRecord,
    MonteCarloResultRepository,
    OOSResult,
    OOSResultRepository,
    SensitivityResultRecord,
    SensitivityResultRepository,
    TransitionLogRepository,
    WalkForwardResultRecord,
    WalkForwardResultRepository,
)
from rtb.storage.db import transaction
from rtb.storage.evidence import (
    ProfessionalApprovalEvidenceRecord,
    ProfessionalApprovalEvidenceRepository,
)
from rtb.storage.repositories import BacktestRepository, Strategy

__all__ = ["freeze_approved_package"]


def _has_funnel_policy(conn: sqlite3.Connection, campaign_id: int) -> bool:
    # Pre-funnel databases retain the stricter legacy true-WFO requirement.
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' "
        "AND name='campaign_execution_fidelity_policies'"
    ).fetchone() is not None and conn.execute(
        "SELECT 1 FROM campaign_execution_fidelity_policies WHERE campaign_id=?", (campaign_id,)
    ).fetchone() is not None


def _professional_evidence_if_required(
    conn: sqlite3.Connection, *, campaign: Campaign, candidate: Candidate
) -> ProfessionalApprovalEvidenceRecord | None:
    """Require complete professional evidence only for profile-bound campaigns.

    Unbound historical campaigns keep their legacy read/freeze behavior; no
    evidence is fabricated or backfilled for them.
    """
    bound = conn.execute(
        "SELECT 1 FROM campaign_execution_profiles WHERE campaign_id=?", (campaign.id,)
    ).fetchone()
    if bound is None:
        migration = conn.execute(
            "SELECT applied_at_utc FROM schema_migrations WHERE version=33"
        ).fetchone()
        if migration is not None:
            try:
                created = datetime.fromisoformat(
                    campaign.created_at_utc.replace("Z", "+00:00")
                )
                applied = datetime.fromisoformat(str(migration[0]).replace("Z", "+00:00"))
                if created.tzinfo is None:
                    created = created.replace(tzinfo=UTC)
                if applied.tzinfo is None:
                    applied = applied.replace(tzinfo=UTC)
                if created < applied:
                    return None
            except (TypeError, ValueError):
                pass
        raise IncompleteApprovalEvidenceError(
            f"candidate {candidate.candidate_id!r} belongs to a post-migration campaign "
            "without an execution profile; freeze refused"
        )
    evidence = ProfessionalApprovalEvidenceRepository(conn).get(candidate.id)
    if evidence is None:
        raise IncompleteApprovalEvidenceError(
            f"candidate {candidate.candidate_id!r} has a tester profile but no complete "
            "professional approval evidence; freeze refused"
        )
    statuses = {
        "tester profile": evidence.tester_profile_status,
        "statistical sufficiency": evidence.statistical_status,
        "causality": evidence.causality_status,
        "true walk-forward": evidence.walk_forward_status,
    }
    incomplete = [f"{name}={status}" for name, status in statuses.items() if status != "PASS"]
    if incomplete:
        raise IncompleteApprovalEvidenceError(
            f"candidate {candidate.candidate_id!r} professional evidence is not conclusively "
            f"passing ({'; '.join(incomplete)}); freeze refused"
        )
    causal = conn.execute(
        "SELECT verdict FROM causal_validation_results WHERE candidate_id=?", (candidate.id,)
    ).fetchone()
    if causal is None or causal[0] != "PASS":
        raise IncompleteApprovalEvidenceError(
            f"candidate {candidate.candidate_id!r} lacks persisted passing causal evidence; "
            "freeze refused"
        )
    if _has_funnel_policy(conn, campaign.id):
        from rtb.campaign.professional_approval import require_funnel_approval_authority

        try:
            require_funnel_approval_authority(conn, campaign=campaign, candidate=candidate)
        except (KeyError, TypeError, ValueError) as error:
            raise IncompleteApprovalEvidenceError(
                f"candidate {candidate.candidate_id!r} funnel authority is incomplete; "
                "freeze refused"
            ) from error
        return evidence
    true_wf = conn.execute(
        "SELECT verdict FROM true_walk_forward_results WHERE candidate_id=?", (candidate.id,)
    ).fetchone()
    if true_wf is None or true_wf[0] != "PASS":
        raise IncompleteApprovalEvidenceError(
            f"candidate {candidate.candidate_id!r} has only temporal-stability/legacy "
            "walk-forward evidence or no passing true walk-forward result; freeze refused"
        )
    return evidence


def _validate_approval_evidence(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    strategy: Strategy,
) -> tuple[OOSResult, WalkForwardResultRecord, SensitivityResultRecord, MonteCarloResultRecord]:
    """Read all FOUR upstream evidence rows FRESH from `conn` -- OUTSIDE
    any transaction -- and require each to be present and `passed=1`;
    the `oos_results` row is additionally required to be bound to THIS
    candidate. Raises `IncompleteApprovalEvidenceError` on the FIRST
    missing/failed/mis-bound row, no mutation performed. PURE reads
    only -- never an INSERT/UPDATE/DELETE against any of these four
    tables (spec requirement "OOS Write-Once Lock and Evidence Tables
    Preserved").

    When the OOS evidence is backtest-linked (`oos.backtest_id is not
    None`), this ALSO verifies the caller-supplied `strategy`'s full
    versioned identity (version/magic_number/symbol/timeframe) against
    the backtest the OOS evidence was actually produced under (F1): the
    strategy_id business-key match checked by
    `freeze_approved_package()`'s guard 0.5 does NOT pin the version, so
    a same-`strategy_id`-but-wrong-version `strategy` could otherwise
    freeze a package whose frozen identity diverges from the version the
    candidate's evidence was measured under. When the OOS evidence has
    no backtest link (`oos.backtest_id is None`), only that strategy_id
    business key is verified upstream (documented residual limitation)."""
    oos = OOSResultRepository(conn).get(campaign.id)
    if oos is None or oos.candidate_id != candidate.id or not oos.passed:
        raise IncompleteApprovalEvidenceError(
            f"candidate {candidate.candidate_id!r} is missing a same-candidate, "
            "passed=1 oos_results row -- approved-package freeze refused"
        )

    if oos.backtest_id is not None:
        try:
            backtest = BacktestRepository(conn).get(oos.backtest_id)
        except KeyError:
            raise IncompleteApprovalEvidenceError(
                f"candidate {candidate.candidate_id!r}'s OOS evidence references "
                f"backtest id {oos.backtest_id!r} which no longer exists -- refusing "
                "to freeze"
            ) from None
        mismatches = [
            (field, strat_value, bt_value)
            for field, strat_value, bt_value in (
                # strategy_id is redundant in practice (magic_number is globally
                # UNIQUE across strategies and every backtest's identity tuple is
                # validated against a registered strategy at ingest, so a matching
                # magic_number already implies a matching strategy_id) -- included
                # anyway so F1 is a complete, self-contained identity pin that does
                # not silently depend on that external uniqueness invariant holding.
                ("strategy_id", strategy.strategy_id, backtest.strategy_id),
                ("version", strategy.version, backtest.strategy_version),
                ("magic_number", strategy.magic_number, backtest.magic_number),
                ("symbol", strategy.symbol, backtest.symbol),
                ("timeframe", strategy.timeframe, backtest.timeframe),
            )
            if strat_value != bt_value
        ]
        if mismatches:
            detail = "; ".join(
                f"{field} (strategy={strat_value!r}, backtest={bt_value!r})"
                for field, strat_value, bt_value in mismatches
            )
            raise IncompleteApprovalEvidenceError(
                f"candidate {candidate.candidate_id!r}'s supplied strategy identity "
                f"does not match backtest id {oos.backtest_id!r}, which the OOS "
                f"evidence was produced under -- mismatched: {detail}: refusing to "
                "freeze a package whose strategy identity does not match the version "
                "the candidate's OOS evidence was produced under"
            )

    walk_forward = WalkForwardResultRepository(conn).get(candidate.id)
    if walk_forward is None or not walk_forward.passed:
        raise IncompleteApprovalEvidenceError(
            f"candidate {candidate.candidate_id!r} is missing a passed=1 "
            "walk_forward_results row -- approved-package freeze refused"
        )

    sensitivity = SensitivityResultRepository(conn).get(candidate.id)
    if sensitivity is None or not sensitivity.passed:
        raise IncompleteApprovalEvidenceError(
            f"candidate {candidate.candidate_id!r} is missing a passed=1 "
            "sensitivity_results row -- approved-package freeze refused"
        )

    monte_carlo = MonteCarloResultRepository(conn).get(candidate.id)
    if monte_carlo is None or not monte_carlo.passed:
        raise IncompleteApprovalEvidenceError(
            f"candidate {candidate.candidate_id!r} is missing a passed=1 "
            "monte_carlo_results row -- approved-package freeze refused"
        )

    return oos, walk_forward, sensitivity, monte_carlo


def freeze_approved_package(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    strategy: Strategy,
    code_sha256: str,
    usage: CampaignUsage,
    now_utc: str,
    reason: str = "",
) -> tuple[Candidate, ApprovedPackageRecord]:
    """Freeze `candidate` (which MUST be `MONTE_CARLO_PASSED`) into an
    immutable, checksummed `approved_packages` row and drive it to
    `APPROVED_FOR_DEMO` -- the sole sanctioned path onto that state.
    `code_sha256` MUST be a precomputed, 64-character lowercase hex
    sha256 digest (e.g. from `rtb.campaign.manifest.hash_ea_source()`)
    of the EA source this package identifies. Returns
    `(updated_candidate, approved_package_record)` on success --
    `updated_candidate` is built from the freshly re-read, persisted
    candidate row (the same row the frozen manifest reflects), with only
    `state` swapped to `APPROVED_FOR_DEMO`, not from the caller-supplied
    `candidate` argument's fields (Judgment Day round-2 Fix 2).

    See the module docstring for the exact guard/write-sequence order
    and the retry-safety guarantee."""
    if candidate.campaign_id != campaign.id:
        raise CandidateOwnershipError(
            f"candidate {candidate.candidate_id!r} belongs to campaign row id "
            f"{candidate.campaign_id!r}, not campaign {campaign.campaign_id!r} "
            f"(row id {campaign.id!r}): approved-package freeze refused"
        )

    if candidate.lineage_strategy_id is None or (
        candidate.lineage_strategy_id != strategy.strategy_id
    ):
        raise IncompleteApprovalEvidenceError(
            f"candidate {candidate.candidate_id!r}'s lineage_strategy_id "
            f"({candidate.lineage_strategy_id!r}) does not match strategy "
            f"{strategy.strategy_id!r}: refusing to freeze a package whose strategy_id "
            "business key does not match the supplied strategy"
        )

    validate_code_sha256(code_sha256)

    if conn.in_transaction:
        raise RuntimeError(
            "freeze_approved_package() must be called OUTSIDE any transaction "
            "already open on `conn` -- it opens its own single `with "
            "transaction(conn):` block for the whole candidate/package write "
            "sequence; calling this function from inside a caller's own open "
            "transaction would silently fold this call's writes into a "
            "transaction it does not own instead of failing loudly, immediately, "
            "here"
        )

    oos, walk_forward, sensitivity, monte_carlo = _validate_approval_evidence(
        conn, campaign=campaign, candidate=candidate, strategy=strategy
    )
    professional = _professional_evidence_if_required(
        conn, campaign=campaign, candidate=candidate
    )
    if professional is not None and _has_funnel_policy(conn, campaign.id):
        from rtb.campaign.professional_approval import require_profiled_final_oos_binding
        from rtb.storage.ingest import StrategyBinding

        try:
            require_profiled_final_oos_binding(conn, campaign=campaign, candidate=candidate,
                binding=StrategyBinding(strategy.strategy_id, strategy.version,
                                        strategy.magic_number, strategy.symbol, strategy.timeframe))
        except (KeyError, TypeError, ValueError) as error:
            raise IncompleteApprovalEvidenceError(
                "funnel final OOS binding is incomplete"
            ) from error
    require_oos_causality_precondition(
        conn,
        campaign_id=campaign.id,
        candidate_id=candidate.id,
        candidate_key=candidate.candidate_id,
        expected_code_sha256=code_sha256,
    )

    # STANDALONE step, OUTSIDE and BEFORE the atomic block below -- see
    # the module docstring (step 3) and every sibling gate/service's own
    # docstring for why this can never leave a half-written state
    # spanning the two transactions.
    enforce_campaign_limits(conn, campaign=campaign, usage=usage, now_utc=now_utc)

    target = CandidateState.APPROVED_FOR_DEMO
    effective_reason = reason or "approval:frozen"

    with transaction(conn):
        campaign_row = conn.execute(
            "SELECT state, campaign_id FROM campaigns WHERE id = ?", (campaign.id,)
        ).fetchone()
        fresh_campaign_state = campaign_row[0] if campaign_row is not None else None
        if fresh_campaign_state is None or (
            CampaignState(fresh_campaign_state) is not CampaignState.ACTIVE
        ):
            raise CampaignClosedError(
                f"campaign {campaign.campaign_id!r} is {fresh_campaign_state!r}, not "
                "ACTIVE: no approved-package freeze accepted"
            )

        # F-C: seal the PERSISTED campaign_id into the immutable manifest,
        # never the caller-supplied `campaign.campaign_id` string. The
        # persisted campaign_id is immutable (migration 012's
        # `campaigns_campaign_id_immutable`), so binding the manifest to
        # THIS freshly-read value means a forged/divergent caller
        # `campaign.campaign_id` can never be frozen into the crown-jewel
        # package -- same spirit as JD-R2's fresh-candidate fix for the rest
        # of the manifest's identity fields.
        fresh_campaign = dataclasses.replace(campaign, campaign_id=campaign_row[1])

        candidate_row = conn.execute(
            "SELECT id, campaign_id, candidate_id, state, params_json, lineage_strategy_id, "
            "generation, optimization_passes, parameter_count, complexity_score, "
            "created_at_utc FROM candidates WHERE id = ?",
            (candidate.id,),
        ).fetchone()
        fresh_candidate_state = candidate_row[3] if candidate_row is not None else None
        if fresh_candidate_state is None or (
            CandidateState(fresh_candidate_state) is not CandidateState.MONTE_CARLO_PASSED
        ):
            raise IllegalTransitionError(
                f"candidate {candidate.candidate_id!r} is {fresh_candidate_state!r}, not "
                "MONTE_CARLO_PASSED: the approved-package freeze gate only evaluates "
                "candidates at that state"
            )

        # Judgment Day Fix 2 (resilience/reliability): the manifest below
        # is built from THIS freshly re-read row -- the persisted bytes
        # -- not from the caller-supplied `candidate` argument, which may
        # be a stale/divergent in-memory copy (a caller-trust TOCTOU on
        # the crown-jewel package). `candidate_row` was just read inside
        # this same transaction, immediately before the manifest build,
        # so it reflects exactly what is committed.
        fresh_candidate = Candidate(*candidate_row)

        # Judgment Day round-2 Fix 2: re-verify the strategy_id business-key
        # guard against THIS freshly re-read row -- the same one the
        # manifest below is built from -- not merely the caller-supplied
        # `candidate` argument checked in guard 0.5 above. A stale
        # caller-supplied candidate could carry a `lineage_strategy_id`
        # that happens to pass guard 0.5 while the persisted row's own
        # lineage has since diverged; failing this re-check closed, with no
        # mutation, before the manifest is ever built, closes that TOCTOU
        # exactly like the manifest-source fix above closes it for the rest
        # of the candidate's fields. This re-check pins only the
        # strategy_id business key; the versioned identity
        # (version/magic_number/symbol/timeframe) is pinned separately, in
        # `_validate_approval_evidence()`'s backtest-linked branch (F1),
        # against the persisted OOS backtest.
        if fresh_candidate.lineage_strategy_id is None or (
            fresh_candidate.lineage_strategy_id != strategy.strategy_id
        ):
            raise IncompleteApprovalEvidenceError(
                f"candidate {fresh_candidate.candidate_id!r}'s freshly re-read "
                f"lineage_strategy_id ({fresh_candidate.lineage_strategy_id!r}) does "
                f"not match strategy {strategy.strategy_id!r}: refusing to freeze a "
                "package whose strategy_id business key does not match the supplied "
                "strategy"
            )

        current = CandidateState.MONTE_CARLO_PASSED
        legal_targets = CANDIDATE_TRANSITIONS[current]
        if target not in legal_targets:
            raise IllegalTransitionError(
                f"{current.value} -> {target.value} is not a legal candidate transition "
                f"(legal targets from {current.value}: "
                f"{sorted(s.value for s in legal_targets) or 'none (terminal state)'})"
            )

        manifest = build_manifest(
            strategy=strategy,
            campaign=fresh_campaign,
            candidate=fresh_candidate,
            code_sha256=code_sha256,
            oos=oos,
            walk_forward=walk_forward,
            sensitivity=sensitivity,
            monte_carlo=monte_carlo,
            professional_lineage_json=(professional.lineage_json if professional else None),
            professional_policy_json=(professional.policy_json if professional else None),
        )
        manifest_json = canonical_manifest_json(manifest)
        checksum = package_sha256(manifest_json.encode("utf-8"))

        # THE INSERT-BEFORE-UPDATE ORDERING migration 007's structural
        # lock requires: this row must already exist when the candidate
        # UPDATE below runs.
        package = ApprovedPackageRepository(conn).insert(
            candidate_id=candidate.id,
            manifest_json=manifest_json,
            code_sha256=code_sha256,
            package_sha256=checksum,
            recorded_at_utc=now_utc,
        )

        # F4: compare-and-swap the candidate UPDATE, asserting exactly one
        # row changed. The fresh in-transaction re-read above already guards
        # `state`; this CAS makes the WRITE itself atomic against a
        # concurrent change between that re-read and this UPDATE (belt-and-
        # suspenders). Raising inside this transaction rolls the
        # `approved_packages` insert back too.
        cursor = conn.execute(
            "UPDATE candidates SET state = ? WHERE id = ? AND state = ? AND campaign_id = ?",
            (target.value, candidate.id, current.value, campaign.id),
        )
        if cursor.rowcount != 1:
            raise StaleCandidateStateError(
                f"candidate {candidate.candidate_id!r} was not in expected state "
                f"{current.value!r} owned by campaign {campaign.campaign_id!r} at freeze "
                "write time (concurrent modification or ownership mismatch): freeze refused"
            )
        TransitionLogRepository(conn).append(
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            from_state=current.value,
            to_state=target.value,
            reason=effective_reason,
            occurred_at_utc=now_utc,
        )

    # Judgment Day round-2 Fix 2: return a `Candidate` built from
    # `fresh_candidate` -- the same freshly re-read, persisted row the
    # manifest was built from inside the transaction above -- not from
    # the caller-supplied `candidate` argument's fields. Returning the
    # caller's own (possibly stale/divergent) copy with only `state`
    # swapped would let the caller's next action act on a returned
    # object whose non-state fields don't match what was actually frozen
    # into the manifest.
    updated = dataclasses.replace(fresh_candidate, state=target.value)
    return updated, package
