"""The sanctioned minting writer (change `rtb-flow-generation-front`,
Slice 4a, design-slice4a.md § "Minting writer") -- the flow-side analogue
of `rtb.campaign.approval_gate`/`optimization_gate`: turns a `GENERATED`
`rtb.flow.generation.GenerationResult` into a `candidates` row at
`GENERATED`, or finalizes a `GENERATION_FAILED` result with no candidate
at all.

Placement rationale (`rtb.flow.minting`, not a `rtb.campaign` module):
the generation front is UPSTREAM of the campaign pipeline and terminates
by minting a candidate. `rtb.flow` may depend on `rtb.campaign`/
`rtb.storage` (downstream); `rtb.campaign` (the hardened, independently
-testable core) must never learn about the generation front. So this
writer lives in `rtb.flow` and imports `rtb.campaign.limits.
enforce_campaign_limits`/`rtb.storage.campaigns.CandidateRepository` --
there is no circular import (`rtb.campaign` never imports `rtb.flow`;
task 10.6 confirms this holds in both directions). SQL still lives only
in the storage layer (`rtb.storage.strategy_designs.
StrategyDesignRepository`, `rtb.storage.campaigns`) -- this module never
issues its own `strategy_designs` SQL, only calls into the repositories
that already own it.

DEVIATION FROM design-slice4a.md's literal prose (documented here,
prominently, mirroring this codebase's own "DEVIATION NOTE" convention
in `storage/schema.py`'s migration 007 comment): the design describes
`mint_generated_candidate()` calling `rtb.campaign.machine.transition()`
for the `IDEA -> GENERATED` edge FROM INSIDE this writer's own ONE `with
transaction(conn):` block. That is structurally IMPOSSIBLE in this
codebase: `transition()` unconditionally calls `rtb.campaign.limits.
enforce_campaign_limits()`, which itself raises `RuntimeError` if `conn`
is ALREADY inside an open transaction (`limits.py`'s own docstring: its
campaign-rejection commit MUST durably survive even though it goes on to
raise `CampaignLimitExceededError` afterward -- it cannot merely JOIN an
already-open outer transaction). Empirically verified: calling
`transition()` from inside an open `with transaction(conn):` block raises
that exact `RuntimeError` immediately. This is PRECISELY why every
existing campaign gate in this codebase (`optimization_gate`,
`sensitivity_gate`, `walk_forward_gate`, `montecarlo_gate`,
`approval_gate`) never calls `machine.transition()` either -- each calls
`enforce_campaign_limits()` as a STANDALONE step BEFORE opening its own
atomic block, then hand-rolls the CAS `UPDATE candidates SET state = ...`
+ `transition_log` append itself, inside that block. This module follows
the SAME established pattern: `enforce_campaign_limits()` runs standalone
before `mint_generated_candidate()`'s one atomic block opens; inside that
block, the `IDEA -> GENERATED` CAS UPDATE + `transition_log` append are
hand-rolled, using the IDENTICAL SQL shape `rtb.campaign.machine.
transition()` itself uses (`UPDATE candidates SET state = ? WHERE id = ?
AND state = ? AND campaign_id = ?`, `rowcount != 1` -> `StaleCandidateStateError`).
Only two of `machine.transition()`'s guards are relevant on this fixed
edge and are replicated inline: guard 1 (campaign must be `ACTIVE`,
checked against the caller-supplied `campaign` snapshot, exactly as
`transition()` itself does) and guard 3 (`enforce_campaign_limits()`).
Guards 2/2.5/2.6-2.9 (OOS/approval/robustness write-once locks) never
apply -- none of those targets is `GENERATED`. Guard 4 (transition-table
lookup) is statically always-true here: `CandidateRepository.create()`
only ever creates a candidate at `IDEA`, and `CANDIDATE_TRANSITIONS[IDEA]
= {GENERATED, CANDIDATE_REJECTED}` always contains `GENERATED` -- so this
edge can never be illegal, and a redundant dynamic lookup is skipped.
Guard 5 (candidate ownership) is likewise structurally unreachable: this
writer creates the candidate itself, under `campaign.id`, so
`candidate.campaign_id == campaign.id` holds by construction -- there is
no path to a mismatched snapshot the way an externally-supplied
`candidate` argument (as `transition()`'s own callers pass) could carry.
The atomicity guarantee this design most cares about (design § "Retry-
safety / atomicity") is UNCHANGED by this deviation: the candidate
create, the state UPDATE, the `transition_log` append, and the
`strategy_designs` finalize all still land inside ONE `with
transaction(conn):` block -- exactly what task 9.10's rollback test
requires -- it is only the CODE PATH producing the UPDATE that differs
(hand-rolled here, `transition()`'s own internal code there), never the
SQL shape, the guard semantics, or the atomicity boundary.

Ownership boundary (design § "Draft registration" / task 8.1):
`validate_strategy_design_for_registration(design)` is the PRIMARY
admission gate at `StrategyDesignRepository.draft()`'s CALL SITE --
draft-time, before `design_json` becomes write-once immutable
(`rtb.flow.authoring.register_strategy_design()` calls it there; R2-B
CRITICAL, design-round2.md § R2-B, moved the admission rules -- B1's
tolerance ceiling, B3's risk envelope, B5's contradiction check -- out
of the plain structural `validate_strategy_design()` into this
registration-only variant, so a documentation-drift correction here is
part of round 3, design-round3.md § R3-6, item 4: this paragraph used
to name the STRUCTURAL function as the primary gate, which stopped being
accurate the moment R2-B shipped). This module does NOT call `draft()`
itself. `mint_generated_candidate()`'s own `validate_strategy_design()`
call (guard 0.5 below) is DEFENSIVE re-validation, over an
already-immutable, already-validated `design_json`, using the plain
STRUCTURAL function deliberately -- never the registration variant,
which could newly reject a grandfathered design on read-back -- and is
provably redundant on the sanctioned path, kept only as defense-in-depth,
never the primary gate.

Propagated errors (design § "Typed errors", amended per the deviation
above): `rtb.campaign.errors.CampaignClosedError` (guard 1, and the
CAS UPDATE's own race re-typing) and `CampaignLimitExceededError`
(the standalone `enforce_campaign_limits()` call) propagate from THIS
module's own inline guard logic, not from a nested `machine.transition()`
call. `StaleCandidateStateError` propagates from the hand-rolled CAS
UPDATE on a rowcount mismatch. `rtb.storage.errors.
OOSWriteOnceViolationError`/`InvalidCandidateStateError` still propagate
UNCHANGED from the nested `CandidateRepository.create()` call, exactly as
originally documented. `CandidateOwnershipError`/`IllegalTransitionError`
are documented as UNREACHABLE on this fixed `IDEA -> GENERATED` edge (see
the deviation note above) -- no test in `test_flow_minting.py` attempts
to exercise them here (task 9.15)."""

from __future__ import annotations

import json
import re
import sqlite3

from rtb.campaign.errors import CampaignClosedError, StaleCandidateStateError
from rtb.campaign.limits import CampaignUsage, enforce_campaign_limits
from rtb.campaign.states import CampaignState
from rtb.flow.errors import (
    CampaignUsageMismatchError,
    GenerationNotSuccessfulError,
    StrategyDesignBindingError,
)
from rtb.flow.generation import GenerationOutcomeKind, GenerationResult
from rtb.flow.models import StrategyDesign
from rtb.flow.validator import validate_strategy_design
from rtb.storage.campaigns import Campaign, Candidate, CandidateRepository, TransitionLogRepository
from rtb.storage.db import transaction
from rtb.storage.strategy_designs import StrategyDesignRecord, StrategyDesignRepository

__all__ = ["mint_generated_candidate", "record_generation_failure"]

_CODE_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")

_DECLARED_DIRECTIONS_FIELD = "declared_directions"
"""The ONE additive `StrategyDesign` field the mint's document-binding guard
accommodates -- see `_stored_design_document_binds()`. Spelled once, here, so
the field's name cannot drift between the key-presence check and the canonical
segment below."""

_DECLARED_DIRECTIONS_ABSENT_SEGMENT = '"declared_directions":null,'
"""The EXACT canonical-JSON segment `StrategyDesign.model_dump_json()` emits
for an undeclared (`None`) direction declaration, trailing comma included.

`declared_directions` is declared between `market` and `behavior`, so its
serialized entry is never the LAST key of the document and always carries a
trailing comma. That position is what makes the byte-level removal in
`_stored_design_document_binds()` a surgical single-field edit rather than a
re-serialization: every other byte of the document is compared unchanged."""


def _require_code_sha256_shape(code_sha256: str) -> None:
    """SHAPE CHECK ONLY -- raises `ValueError` unless `code_sha256` is
    exactly 64 lowercase hex characters. This function does NOT hash,
    read, or in any way inspect an artifact's bytes, and it never
    receives one: its one parameter is a `str`, nothing else. It happily
    accepts a well-formed digest that corresponds to no real artifact at
    all -- e.g. `'a' * 64` -- because a string that merely LOOKS like a
    sha256 digest is indistinguishable, by shape alone, from one that is
    genuinely bound to a compiled `.ex5`.

    THE BINDING GUARANTEE (i.e. "this digest really is this artifact's
    sha256") is NOT provided here and never has been -- it is provided
    entirely by the ONE sanctioned caller that ever produces a real
    `code_sha256` for a live mint: `rtb.flow.verification.
    freeze_and_mint()`, whose own docstring documents computing
    `final_ex5_sha256` (via `_hash_ex5()`) from the real, freshly-stat'd
    `.ex5` bytes "with NOTHING between it and the mint" and passing that
    exact value through as `code_sha256` -- so the binding is real on
    the sanctioned path, but that is a property of `freeze_and_mint()`'s
    own call sequence, not of this function. A caller that invokes
    `mint_generated_candidate()` DIRECTLY, bypassing `freeze_and_mint()`,
    gets ONLY this shape check -- a syntactically well-formed but
    content-arbitrary digest is accepted, and no error is raised.

    Naming/docstring correction (change
    `rtb-flow-schema-minting-hardening`, DEFECT 2): this function was
    previously named `_validate_code_sha256`, with a docstring that
    described only its shape check but never said so explicitly enough
    to preclude the opposite reading -- one auditor's report claimed,
    citing this function's docstring as its own evidence, that
    `mint_generated_candidate()` "verifies the sha256 digest against the
    artifact's UTF-8 bytes and rejects any divergent digest". That
    claim was never true of this function (it takes no bytes argument to
    compare against) and mirrors `rtb.campaign.manifest.
    validate_code_sha256()`'s own identical, deliberately shape-only,
    one-`str`-parameter design (design § "Minting writer", guard 0.6) --
    kept that way here rather than strengthened at this boundary; see
    this function's call site in `mint_generated_candidate()`'s own
    docstring for why file IO does not belong in this module."""
    if not isinstance(code_sha256, str) or _CODE_SHA256_PATTERN.fullmatch(code_sha256) is None:
        raise ValueError(
            f"code_sha256 must be a 64-character lowercase hex sha256 digest, got {code_sha256!r}"
        )


def _selected_params_json(design: StrategyDesign) -> str:
    """`{p.name: p.default for p in design.parameters}`, sorted-compact
    JSON -- the SAME selected-param projection `rtb.flow.generation.
    scaffold_project()` writes to `params.json` (design § "mint_
    generated_candidate() -- the success path", step b), deterministic."""
    return json.dumps(
        {parameter.name: parameter.default for parameter in design.parameters},
        sort_keys=True,
        separators=(",", ":"),
    )


def _stored_design_document_binds(stored_design_json: str, fresh_design_json: str) -> bool:
    """True iff the stored `strategy_designs.design_json` text binds
    `fresh_design_json` strongly enough for a mint to proceed.

    STRICT BYTE EQUALITY IS THE RULE, and it stays the rule for every field
    that has ever existed on a `StrategyDesign`: two bytes differ anywhere
    outside the one accommodation below and this returns `False`. That
    strictness is the whole point of the guard -- `design_json` is write-once,
    so a mint is bound to the exact frozen design TEXT and never to a
    re-serialization that merely looks equivalent.

    THE ONE ACCOMMODATION (feature `reusable-strategy-library`, work unit T4a).
    `StrategyDesign.declared_directions` is an ADDITIVE optional field whose
    canonical serialization is `"declared_directions":null` when nothing is
    declared. A design registered BEFORE the field existed has a stored
    document with no such key at all, while the same design re-validated today
    -- `StrategyDesign.model_validate_json(stored)` followed by
    `model_dump_json()`, which is exactly how `freeze_and_mint()` obtains the
    `design` it hands to `mint_generated_candidate()` -- emits the key as
    `null`. Under plain byte equality every such row was refused with
    `StrategyDesignBindingError`, which made every pre-T4a `DRAFTED` design
    structurally unmintable.

    So the stored text is also accepted when it is byte-identical to the fresh
    text with THAT ONE segment deleted. The assertion stays exact and narrow:

    - every other byte of the document must match literally, so a changed
      `behavior`, parameter, example or any other field is still refused;
    - the stored document must carry NO `declared_directions` key at all, so
      the accommodation can never rewrite a declaration that already exists.
      A stored `"declared_directions":null` is compared as a key like every
      other, and a stored `"declared_directions":["long"]` likewise.

    That last property is what makes DECLARED-DIRECTION SUBSTITUTION
    impossible in both directions. A fresh design that declares `long` where
    the row declared nothing serializes a JSON array, not the `null` segment,
    so nothing is removed and the comparison fails; a fresh design that
    declares nothing where the row declared `long` fails against the row's own
    bytes. The declaration recorded in the row is the only one a mint can ever
    confirm.

    Key presence is read from the PARSED document, never from a substring scan,
    so prose that merely contains those characters cannot be mistaken for the
    field. A stored document that is not a JSON object (unparseable, or a bare
    scalar) binds nothing and is refused."""
    if stored_design_json == fresh_design_json:
        return True
    try:
        stored_document = json.loads(stored_design_json)
    except json.JSONDecodeError:
        return False
    if not isinstance(stored_document, dict):
        return False
    if _DECLARED_DIRECTIONS_FIELD in stored_document:
        return False
    return stored_design_json == fresh_design_json.replace(
        _DECLARED_DIRECTIONS_ABSENT_SEGMENT, "", 1
    )


def mint_generated_candidate(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    design: StrategyDesign,
    design_id: str,
    candidate_id: str,
    generation: int,
    complexity_score: float,
    code_sha256: str,
    usage: CampaignUsage,
    now_utc: str,
    generation_result: GenerationResult,
    reason: str = "",
) -> tuple[Candidate, StrategyDesignRecord]:
    """Mint `design`'s `DRAFTED` `strategy_designs` row (`design_id`)
    into a new `candidates` row at `GENERATED`, atomically. Returns
    `(updated_candidate, finalized_design_record)` on success.

    Guards, in order, BEFORE any mutation (design § "mint_generated_
    candidate() -- the success path"; see this module's own docstring
    for the documented deviation in HOW guards 1/3 are enforced):

    0. `generation_result.kind is GenerationOutcomeKind.GENERATED` --
       else `GenerationNotSuccessfulError`. Pure.
    0.5. `validate_strategy_design(design)` -- defensive re-check, pure,
       no DB (see this module's own docstring, "Ownership boundary").
    0.6. `code_sha256` is a 64-character lowercase hex digest -- else
       `ValueError`. Pure, and SHAPE-ONLY (`_require_code_sha256_shape()`,
       renamed from `_validate_code_sha256` -- change
       `rtb-flow-schema-minting-hardening`, DEFECT 2, see that function's
       own docstring for the full finding): this guard never reads or
       hashes any artifact and cannot detect a well-formed digest that
       corresponds to no real `.ex5` at all. The BINDING guarantee (that
       `code_sha256` really is the minted artifact's own digest) is
       supplied entirely by `rtb.flow.verification.freeze_and_mint()`,
       the one sanctioned caller of this function for a live mint, which
       re-hashes the real `.ex5` bytes immediately before calling this
       function and passes that exact value through -- NOT by this
       function or this module, which never performs file IO at all (by
       design; see the module docstring above, "SQL still lives only in
       the storage layer" -- file IO belongs to `rtb.flow.verification`
       alone). A caller that invokes `mint_generated_candidate()`
       directly, bypassing `freeze_and_mint()`, gets only this shape
       check.
    1. Fail-loud: `RuntimeError` if `conn` is ALREADY inside an open
       transaction -- before touching `conn` at all.
    1.5. Campaign must be `ACTIVE` (checked against the caller-supplied
       `campaign` snapshot) -- else `CampaignClosedError`.
    1.6. `enforce_campaign_limits(conn, campaign=campaign, usage=usage,
       now_utc=now_utc)` -- STANDALONE, before the atomic block opens
       (mirrors every campaign gate's own step-3 ordering) -- a violated
       limit rejects the campaign, durably, and raises
       `CampaignLimitExceededError`; nothing is minted.

    Then ONE `with transaction(conn):` block: re-reads the
    `strategy_designs` row for `design_id` FRESH and requires
    `status == 'DRAFTED'`, `campaign_id == campaign.id`, `candidate_id is
    None`, and `_stored_design_document_binds(fresh_design.design_json,
    design.model_dump_json())` (binds the mint to the exact frozen design
    text -- byte-literal for every pre-existing field, with the ONE narrow
    legacy accommodation `declared_directions` needs; see that helper's own
    docstring) -- else `StrategyDesignBindingError`, no
    mutation; creates the candidate at `IDEA` with `lineage_strategy_id
    = design.strategy_id` (change `flow-minting-lineage-strategy-id` --
    see the `create()` call site for why INSERT is the only moment that
    column can ever be written, and what the previous unconditional
    `None` cost); CAS-updates it to `GENERATED` + appends the
    `transition_log` row; asserts the persisted lineage is what was
    written (a narrow `RuntimeError` assertion -- read its own comment
    for what it deliberately does NOT claim); finalizes the
    `strategy_designs` row via `StrategyDesignRepository.
    finalize_generated()`. `rtb.storage.errors.
    OOSWriteOnceViolationError`/`InvalidCandidateStateError`/
    `StrategyDesignStateError` propagate unchanged from the nested calls
    (see this module's own docstring)."""
    if generation_result.kind is not GenerationOutcomeKind.GENERATED:
        raise GenerationNotSuccessfulError(
            f"mint_generated_candidate() requires a GENERATED result, got "
            f"{generation_result.kind!r} for design_id {design_id!r}: refusing to mint"
        )

    validate_strategy_design(design)

    _require_code_sha256_shape(code_sha256)

    if conn.in_transaction:
        raise RuntimeError(
            "mint_generated_candidate() must be called OUTSIDE any transaction already open "
            "on `conn` -- it opens its own single `with transaction(conn):` block for the "
            "whole design-binding/candidate-create/transition/finalize write sequence; "
            "calling this function from inside a caller's own open transaction would "
            "silently fold this call's writes into a transaction it does not own instead of "
            "failing loudly, immediately, here"
        )

    if CampaignState(campaign.state) is not CampaignState.ACTIVE:
        raise CampaignClosedError(
            f"campaign {campaign.campaign_id!r} is {campaign.state!r}, not ACTIVE: no "
            "generation minting accepted"
        )

    # BEFORE `enforce_campaign_limits()`, and the ordering is the whole
    # point. The limit check and the persisted row must describe the SAME
    # candidate: `usage` is built by an injected `usage_fn` that never
    # sees these two arguments, so nothing otherwise stops the caps being
    # validated against one pair of numbers while a different pair is
    # written to the candidates row -- a candidate persisted at
    # generation 999 while the ceiling was checked against a compliant 1.
    #
    # Running this check second would leave the WORSE half of that same
    # wiring bug open: `enforce_campaign_limits()` does not merely raise
    # on a violation, it durably commits `CAMPAIGN_REJECTED` first. So a
    # `usage` that both mismatches AND exceeds a cap would irreversibly
    # close an ACTIVE research campaign on numbers that describe nothing
    # real, before this guard ever ran. A mismatch is always a wiring
    # bug, never a legitimate state, so it must be refused before
    # anything can be written on its behalf.
    if usage.generation != generation or usage.complexity_score != complexity_score:
        raise CampaignUsageMismatchError(
            f"usage reports generation={usage.generation!r}/complexity_score="
            f"{usage.complexity_score!r} but this mint would persist generation="
            f"{generation!r}/complexity_score={complexity_score!r}; the campaign limits "
            "would be checked against values the candidate does not carry"
        )

    # STANDALONE step, OUTSIDE and BEFORE the atomic block below -- see
    # this module's own docstring ("DEVIATION FROM design-slice4a.md")
    # for why `enforce_campaign_limits()` cannot be called from inside
    # that block, and every campaign gate's own identical step-3
    # ordering for precedent.
    enforce_campaign_limits(conn, campaign=campaign, usage=usage, now_utc=now_utc)

    design_json = design.model_dump_json()
    effective_reason = reason or "generation:minted"

    with transaction(conn):
        fresh_design = StrategyDesignRepository(conn).get(design_id)
        if (
            fresh_design is None
            or fresh_design.status != "DRAFTED"
            or fresh_design.campaign_id != campaign.id
            or fresh_design.candidate_id is not None
            # Byte-literal equality of the whole stored document, plus the
            # one narrow `declared_directions` legacy accommodation -- see
            # `_stored_design_document_binds()` for why the accommodation
            # cannot widen to any other field or to a direction substitution.
            or not _stored_design_document_binds(fresh_design.design_json, design_json)
        ):
            raise StrategyDesignBindingError(
                f"strategy_designs row for design_id {design_id!r} does not match the "
                f"expected DRAFTED/campaign/design binding (fresh row: {fresh_design!r}): "
                "refusing to mint"
            )

        try:
            created_candidate = CandidateRepository(conn).create(
                campaign_id=campaign.id,
                candidate_id=candidate_id,
                params_json=_selected_params_json(design),
                generation=generation,
                parameter_count=len(design.parameters),
                complexity_score=complexity_score,
                created_at_utc=now_utc,
                state="IDEA",
                # Change `flow-minting-lineage-strategy-id`. This was an
                # unconditional `None`, carrying no justifying comment, and
                # that single value made `APPROVED_FOR_DEMO` -- System A's
                # terminal state and the whole handoff point to System B --
                # structurally unreachable for every candidate this writer
                # has ever minted.
                #
                # `lineage_strategy_id` is the candidate's OWN business key,
                # not an ancestry pointer: `schema.py`'s column comment says
                # "joins strategies.strategy_id once registered".
                # `rtb.campaign.approval_gate.freeze_approved_package()`
                # REQUIRES it non-NULL and equal to the supplied
                # `strategy.strategy_id`, twice -- guard 0.5 on the caller's
                # snapshot, then again against a fresh in-transaction re-read
                # -- so a NULL here is a guaranteed
                # `IncompleteApprovalEvidenceError` at the last gate.
                #
                # It could never be backfilled either: migration 002's
                # `candidates_freeze_after_campaign_oos` trigger names
                # `lineage_strategy_id` among the columns frozen once the
                # campaign's `oos_results` row exists, so a repair UPDATE is
                # refused ('campaign OOS closed: candidate logic is
                # immutable'). INSERT is the only moment this column can ever
                # be written -- which is why the fix has to live here.
                #
                # `design.strategy_id` invents no new source of truth: it is
                # the SAME field `rtb.orchestrator.__main__.
                # _design_strategy_id()` already reads back out of this
                # design's own persisted `design_json` to resolve the
                # `strategies` row the approval gate is later handed (design
                # decision D4, chosen precisely so that identity "could not
                # desync from the row"). Writing it at step 1 therefore fixes,
                # from the same source, the value the gate demands at step 9.
                lineage_strategy_id=design.strategy_id,
            )
        except sqlite3.IntegrityError as exc:
            if str(exc) == "candidates are append-only: a row with this identity already exists":
                raise StaleCandidateStateError(
                    "candidate identity was minted concurrently"
                ) from exc
            raise

        # Hand-rolled IDEA -> GENERATED CAS UPDATE + transition_log
        # append -- the SAME SQL shape `rtb.campaign.machine.transition()`
        # itself issues (see this module's own docstring for why
        # `transition()` cannot be called here directly).
        try:
            cas_cursor = conn.execute(
                "UPDATE candidates SET state = ? WHERE id = ? AND state = ? AND campaign_id = ?",
                ("GENERATED", created_candidate.id, "IDEA", campaign.id),
            )
        except sqlite3.IntegrityError as exc:
            live_campaign = conn.execute(
                "SELECT state FROM campaigns WHERE id = ?", (campaign.id,)
            ).fetchone()
            if live_campaign is not None and live_campaign[0] != CampaignState.ACTIVE.value:
                raise CampaignClosedError(
                    f"campaign {campaign.campaign_id!r} is {live_campaign[0]!r}, not ACTIVE "
                    "(concurrently closed before the mint committed): minting refused"
                ) from exc
            raise
        if cas_cursor.rowcount != 1:
            raise StaleCandidateStateError(
                f"candidate {candidate_id!r} was not IDEA/owned by campaign "
                f"{campaign.campaign_id!r} at write time (concurrent modification): "
                "minting refused"
            )
        TransitionLogRepository(conn).append(
            campaign_id=campaign.id,
            candidate_id=created_candidate.id,
            from_state="IDEA",
            to_state="GENERATED",
            reason=effective_reason,
            occurred_at_utc=now_utc,
        )
        transitioned_candidate = CandidateRepository(conn).get(candidate_id)

        # Change `flow-minting-lineage-strategy-id`. A DELIBERATELY NARROW
        # post-write assertion over the row this block has just re-read
        # anyway, INSIDE the atomic block so a mismatch rolls the entire
        # mint back rather than committing a candidate that can never be
        # approved.
        #
        # It asserts EXACTLY ONE thing: the `lineage_strategy_id` passed to
        # `create()` above is the value actually persisted. It does NOT and
        # cannot verify that `design.strategy_id` is the RIGHT identity --
        # no `strategies` row need exist at mint time at all (the
        # orchestrator registers it later, from this same `design_json`), so
        # there is nothing here to check it against. Do not read this guard
        # as provenance.
        #
        # Unreachable today, and kept anyway only because of THIS column's
        # peculiar economics: it is write-once by trigger from the moment
        # the campaign's `oos_results` row lands, and a wrong or absent
        # value is not detected until the approval gate -- nine states
        # later, after the campaign's single write-once out-of-sample look
        # has already been spent, with no recovery inside that campaign. A
        # future migration or repository change that silently dropped the
        # column on INSERT would reproduce exactly the defect this change
        # closes, and would again surface only at that unrecoverable point.
        # `RuntimeError`, not a `MintingError`: every `MintingError`
        # subclass documents a caller-input refusal with no mutation, which
        # this is not -- it is a storage-layer regression, and it belongs in
        # the same fail-loud bucket as this function's own
        # `conn.in_transaction` guards.
        if transitioned_candidate.lineage_strategy_id != design.strategy_id:
            raise RuntimeError(
                f"candidate {candidate_id!r} persisted lineage_strategy_id "
                f"{transitioned_candidate.lineage_strategy_id!r}, not the "
                f"{design.strategy_id!r} this mint wrote; the column is frozen by "
                "`candidates_freeze_after_campaign_oos` once the campaign's oos_results "
                "row exists, so committing this row would make APPROVED_FOR_DEMO "
                "permanently unreachable for it -- rolling the whole mint back instead"
            )

        finalized_design = StrategyDesignRepository(conn).finalize_generated(
            design_id=design_id,
            candidate_id=transitioned_candidate.id,
            code_sha256=code_sha256,
            finalized_at_utc=now_utc,
        )

    return transitioned_candidate, finalized_design


def record_generation_failure(
    conn: sqlite3.Connection,
    *,
    design_id: str,
    failure_stage: str,
    now_utc: str,
    reason: str = "",
) -> StrategyDesignRecord:
    """Finalize `design_id`'s `DRAFTED` `strategy_designs` row to
    `GENERATION_FAILED`, atomically. NO `candidates` write of any kind
    happens here -- the `(status = 'GENERATED') = (candidate_id IS NOT
    NULL)` CHECK (migration 015) structurally guarantees the row keeps
    `candidate_id IS NULL` (design § "record_generation_failure() -- the
    failure path (no candidate)").

    Fail-loud: `RuntimeError` if `conn` is ALREADY inside an open
    transaction, before any read. Then ONE `with transaction(conn):`
    block re-reads the design row FRESH and requires `status ==
    'DRAFTED'` -- else `StrategyDesignBindingError`, no mutation -- then
    finalizes it via `StrategyDesignRepository.finalize_failed()`.

    `reason` is accepted for call-site symmetry with `mint_generated_
    candidate()` even though this path never issues any candidate-state
    transition -- there is no candidate/campaign audit trail to attach it
    to on the failure path; it is currently unused beyond documenting
    caller intent at this call site."""
    if conn.in_transaction:
        raise RuntimeError(
            "record_generation_failure() must be called OUTSIDE any transaction already "
            "open on `conn` -- it opens its own single `with transaction(conn):` block for "
            "the design re-read + finalize write sequence; calling this function from "
            "inside a caller's own open transaction would silently fold this call's writes "
            "into a transaction it does not own instead of failing loudly, immediately, here"
        )

    with transaction(conn):
        fresh_design = StrategyDesignRepository(conn).get(design_id)
        if fresh_design is None or fresh_design.status != "DRAFTED":
            raise StrategyDesignBindingError(
                f"strategy_designs row for design_id {design_id!r} is not DRAFTED (fresh "
                f"row: {fresh_design!r}): refusing to record a generation failure"
            )

        finalized_design = StrategyDesignRepository(conn).finalize_failed(
            design_id=design_id,
            failure_stage=failure_stage,
            finalized_at_utc=now_utc,
        )

    return finalized_design
