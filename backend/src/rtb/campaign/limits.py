"""Campaign limits — the 6 required ceiling values and their
deterministic, atomic enforcement (task 4.1-4.4, change
`phase-4-campaign-state-machine`, PR2).

`CampaignLimits` is a frozen dataclass with no defaults: every one of
the six required fields must be supplied explicitly (spec
`campaign-limits`, requirement "Every Campaign MUST Declare All Six
Limits at Creation" — no "unlimited" sentinel). `from_mapping()` is the
domain-layer twin of
`rtb.storage.campaigns._validate_limits()` (storage already enforces
presence/positivity at `CampaignRepository.create()`; this repeats the
same check so `rtb.campaign` never depends on a row round-tripping
through storage just to validate a limits mapping) — it reuses
`rtb.storage.campaigns.REQUIRED_LIMIT_KEYS` as the single source of
truth for the six key names, so the two validations can never drift
out of sync on WHICH keys are required.

`first_violated_limit()` is a pure function: no DB access, no clock
reads, deterministic first-violation-wins order (candidates,
generations, optimization passes, runtime, parameter_count,
complexity_score) — every input is caller-supplied via `CampaignUsage`.
Runtime is checked with `elapsed_runtime_seconds >=
max_campaign_runtime_seconds` (design: "elapsed runtime >=
max_campaign_runtime -> further transitions rejected"); every other
limit is a strict `>` ceiling.

`enforce_campaign_limits()` is the side-effecting half: on the first
violation it rejects the campaign (`CAMPAIGN_REJECTED`) and appends
ONE audit `transition_log` row, in the SAME transaction (the campaign
`UPDATE` and the log `INSERT` share one `sqlite3` implicit transaction,
committed once by
`rtb.storage.campaigns.TransitionLogRepository.append()`), then raises
`CampaignLimitExceededError`. It is a no-op (returns normally, no
mutation) when no limit is violated.

`complexity_score` is a CALLER-SUPPLIED value in Phase 4 — this module
only enforces the ceiling (`usage.complexity_score >
limits.max_strategy_complexity_score`). The scoring FORMULA that
produces `complexity_score` is deferred to Phase 5 (design's "Open
question", pinned in task 4.4): nothing in `rtb.campaign` computes it.
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass

from rtb.campaign.errors import CampaignLimitExceededError, MissingLimitsError
from rtb.campaign.states import CampaignState
from rtb.storage.campaigns import REQUIRED_LIMIT_KEYS, Campaign, TransitionLogRepository
from rtb.storage.db import transaction

__all__ = [
    "CampaignLimits",
    "CampaignUsage",
    "CampaignUsageInputs",
    "enforce_campaign_limits",
    "first_violated_limit",
]

_INTEGER_LIMIT_KEYS: frozenset[str] = frozenset(
    {"max_candidates", "max_generations", "max_optimization_passes", "max_parameter_count"}
)
"""The four `REQUIRED_LIMIT_KEYS` cast with `int()` in `from_mapping()`
below -- `max_campaign_runtime_seconds` and `max_strategy_complexity_score`
are float-typed and deliberately excluded."""


def _is_finite_number(value: object) -> bool:
    """True iff `value` is a real number representable as a FINITE float.
    Guards `math.isfinite()` against a value it cannot convert -- notably an
    `int` too large for a float (e.g. `10**400`, which JSON decodes without
    bound), which would otherwise escape as an untyped `OverflowError`
    instead of the typed `MissingLimitsError` this validator promises. Only
    reached after the positivity check has confirmed a non-bool int/float."""
    try:
        return math.isfinite(value)
    except (TypeError, OverflowError):
        return False


@dataclass(frozen=True, slots=True)
class CampaignLimits:
    """The 6 required, positive-only ceiling values for one campaign.
    No defaults -- every field must be supplied (spec `campaign-limits`,
    requirement "Every Campaign MUST Declare All Six Limits at
    Creation")."""

    max_candidates: int
    max_generations: int
    max_optimization_passes: int
    max_campaign_runtime_seconds: float
    max_parameter_count: int
    max_strategy_complexity_score: float

    @classmethod
    def from_mapping(cls, limits: Mapping[str, float]) -> CampaignLimits:
        """Build a `CampaignLimits` from a mapping (typically
        `rtb.storage.campaigns.Campaign.limits`). Raises
        `MissingLimitsError` if any of `REQUIRED_LIMIT_KEYS` is absent,
        or present but not a positive number -- no "unlimited" sentinel
        (0, negative, `None`) is ever accepted."""
        missing = [key for key in REQUIRED_LIMIT_KEYS if key not in limits]
        if missing:
            raise MissingLimitsError(
                f"campaign limits missing required keys: {sorted(missing)}"
            )
        non_positive = [
            key
            for key in REQUIRED_LIMIT_KEYS
            if not isinstance(limits[key], (int, float))
            or isinstance(limits[key], bool)
            or limits[key] <= 0
        ]
        if non_positive:
            raise MissingLimitsError(
                f"campaign limits must be positive numbers, got non-positive/invalid "
                f"values for: {sorted(non_positive)}"
            )
        # `from_mapping()` runs on every READ of a persisted campaign's
        # limits (`Campaign.limits` is decoded fresh from `limits_json` on
        # every access), not only at creation -- so these two checks are
        # ALSO the read-time gate against a legacy row persisted before
        # this validation existed. This is intentionally NOT a behavioral
        # backfill: a structurally-invalid persisted value (inf/nan/
        # fractional count) is deliberately rejected fail-closed with a
        # typed error here, never silently accepted for backward
        # compatibility -- silently accepting it would reintroduce the
        # exact bug these checks exist to close.
        non_finite = [key for key in REQUIRED_LIMIT_KEYS if not _is_finite_number(limits[key])]
        if non_finite:
            raise MissingLimitsError(
                f"campaign limits must be finite numbers, got inf/nan or a value out of "
                f"float range for: {sorted(non_finite)}"
            )
        # An `int` value is integral by definition -- no `int()` truncation
        # risk -- so only a `float` needs checking here; `float.is_integer()`
        # is exact and never rounds a large integral value the way
        # `float(x) != int(x)` would above 2**53 (scoped re-judgment R2-2
        # precision fix).
        non_integer = [
            key
            for key in _INTEGER_LIMIT_KEYS
            if isinstance(limits[key], float) and not limits[key].is_integer()
        ]
        if non_integer:
            raise MissingLimitsError(
                f"campaign count limits must be whole numbers (int() would silently "
                f"truncate), got fractional values for: {sorted(non_integer)}"
            )
        return cls(
            max_candidates=int(limits["max_candidates"]),
            max_generations=int(limits["max_generations"]),
            max_optimization_passes=int(limits["max_optimization_passes"]),
            max_campaign_runtime_seconds=float(limits["max_campaign_runtime_seconds"]),
            max_parameter_count=int(limits["max_parameter_count"]),
            max_strategy_complexity_score=float(limits["max_strategy_complexity_score"]),
        )


@dataclass(frozen=True, slots=True)
class CampaignUsage:
    """The current usage counters checked against a `CampaignLimits`.
    Every field is CALLER-supplied -- this module never queries the
    database or reads a clock to compute usage; that is the caller's
    (PR3/PR4 service and integration layer's) responsibility, keeping
    the limit check itself pure and deterministic."""

    candidate_count: int
    generation: int
    optimization_passes: int
    elapsed_runtime_seconds: float
    parameter_count: int
    complexity_score: float


@dataclass(frozen=True, slots=True)
class CampaignUsageInputs:
    """The DECLARED half of a `CampaignUsage`, supplied by the caller of
    `usage_fn` (change `campaign-usage-computation`, design.md Decision
    2) -- the only two `CampaignUsage` fields that cannot be derived
    from persisted database state: `generation` (nothing in the
    codebase computes or increments it -- it is supplied as an argument
    at every call site) and `complexity_score` (the scoring FORMULA is
    deferred; see this module's own docstring). Plus `now_utc`, the
    injected clock reading a `compute_campaign_usage()` implementation
    uses to derive `elapsed_runtime_seconds` -- never a direct wall-clock
    read (spec `campaign-usage-computation`, requirement
    "`elapsed_runtime_seconds` Is `now_utc` Minus the Campaign's
    Persisted Creation Time").

    A frozen, single dataclass parameter rather than three trailing
    positional arguments to `usage_fn`: an `(int, float, str)` positional
    tail invites transposition, and any future field would break every
    implementation and every test fake again. `usage_fn`'s callable type
    widens from 2-arg to 3-arg with this dataclass as the third
    positional parameter; a future field added here with a default
    breaks nothing."""

    now_utc: str
    design_row_id: int | None = None
    # Compatibility-only fields.  They are deliberately ignored by the
    # authoritative computation; keeping them optional avoids breaking
    # in-process adapters while MCP callers migrate to the smaller schema.
    generation: int | None = None
    complexity_score: float | None = None


def first_violated_limit(limits: CampaignLimits, usage: CampaignUsage) -> str | None:
    """The name of the FIRST limit `usage` exceeds, checked in the
    design's fixed deterministic order (candidates, generations,
    optimization passes, runtime, parameter_count, complexity_score),
    or `None` if none are exceeded. Pure function: no DB access, no
    clock reads, no randomness -- identical `(limits, usage)` always
    yields the identical result."""
    if usage.candidate_count > limits.max_candidates:
        return "max_candidates"
    if usage.generation > limits.max_generations:
        return "max_generations"
    if usage.optimization_passes > limits.max_optimization_passes:
        return "max_optimization_passes"
    if usage.elapsed_runtime_seconds >= limits.max_campaign_runtime_seconds:
        return "max_campaign_runtime_seconds"
    if usage.parameter_count > limits.max_parameter_count:
        return "max_parameter_count"
    if usage.complexity_score > limits.max_strategy_complexity_score:
        return "max_strategy_complexity_score"
    return None


def enforce_campaign_limits(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    usage: CampaignUsage,
    now_utc: str,
) -> None:
    """Check `campaign`'s limits against `usage`. If any limit is
    violated (first-violation-wins, deterministic order): reject the
    campaign (`UPDATE campaigns SET state = 'CAMPAIGN_REJECTED'`) and
    append ONE `transition_log` audit row with `reason='limit:<name>'`,
    atomically in ONE `transaction()` (change
    `phase-4b-resilience-hardening`, WU-1) -- either both writes land or
    (on any error before that transaction's commit) neither does -- then
    raises `CampaignLimitExceededError` AFTER that transaction has
    already committed. No-op (returns normally, no mutation) if no limit
    is violated (spec `campaign-limits`, requirement "Exceeding Any Limit
    Deterministically Rejects the Campaign").

    FAIL-LOUD GUARD (WU-1): raises `RuntimeError` immediately -- before
    touching `conn` at all -- if `conn` is ALREADY inside an open
    transaction at entry. This function's rejection MUST durably commit
    even though it goes on to raise `CampaignLimitExceededError`
    afterward -- if this call merely JOINED an already-open outer
    transaction (instead of OWNING its own `BEGIN IMMEDIATE`/`COMMIT`),
    the caller's own subsequent, unhandled raise (this function's own,
    propagating up) would let the OUTER transaction's eventual rollback
    undo the rejection this function just "committed". Every current
    caller (`rtb.campaign.machine.transition()`,
    `rtb.campaign.service.record_oos_result()`) already calls this as a
    GUARD, before opening its own transaction -- so `conn.in_transaction`
    is `False` at every legitimate call site today; this guard exists to
    keep it that way, fail-closed, rather than silently letting a future
    caller break the "rejection survives the raise" guarantee."""
    if conn.in_transaction:
        raise RuntimeError(
            "enforce_campaign_limits() must be called OUTSIDE any transaction "
            "already open on `conn` -- it needs to OWN its own BEGIN "
            "IMMEDIATE/COMMIT so a rejection it commits survives even though "
            "it goes on to raise CampaignLimitExceededError afterward; calling "
            "it from inside a caller's own `with transaction(conn):` would let "
            "that caller's eventual rollback (triggered by this same raise) "
            "undo the rejection this function just committed"
        )

    limits = CampaignLimits.from_mapping(campaign.limits)
    violated = first_violated_limit(limits, usage)
    if violated is None:
        return

    with transaction(conn):
        # F-E: the UPDATE carries a `state = 'ACTIVE'` predicate so a
        # concurrent double-reject is a no-op on the second pass -- a
        # campaign already non-ACTIVE (CAMPAIGN_REJECTED/COMPLETED) is not
        # re-rejected. The audit `transition_log` row is appended ONLY when
        # this UPDATE actually changed a row (`cursor.rowcount == 1`),
        # preventing a duplicate CAMPAIGN_REJECTED audit entry -- one that
        # would otherwise carry a stale `from_state` -- on the losing
        # concurrent reject. The limit error is still raised afterward
        # either way (preserving the existing raise-after-commit semantics).
        cursor = conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ? AND state = 'ACTIVE'",
            (campaign.id,),
        )
        if cursor.rowcount == 1:
            TransitionLogRepository(conn).append(
                campaign_id=campaign.id,
                candidate_id=None,
                # The `rowcount == 1` CAS above just PROVED the persisted row
                # was 'ACTIVE', so the audited transition is provably
                # ACTIVE -> CAMPAIGN_REJECTED. Record the literal proven
                # `from_state` rather than the caller-supplied `campaign.state`
                # snapshot, which could be divergent and would otherwise log a
                # misleading origin (4R reliability lens S1).
                from_state=CampaignState.ACTIVE.value,
                to_state="CAMPAIGN_REJECTED",
                reason=f"limit:{violated}",
                occurred_at_utc=now_utc,
            )
    raise CampaignLimitExceededError(
        f"campaign {campaign.campaign_id!r} exceeded limit {violated!r}"
    )
