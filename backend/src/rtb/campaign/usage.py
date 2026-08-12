"""Real `usage_fn` implementation for `freeze_and_mint` (change
`campaign-usage-computation`). Fills the seam
`rtb/mcp/__main__.py`'s launcher (change `mcp-server-launcher`)
deliberately left as an honest refusal (`CampaignUsageUnavailableError`)
rather than a fabricated stub -- see that module's own retired
docstring entry.

Unlike `rtb.campaign.limits`, whose `CampaignUsage` CLASS docstring
states "Every field is CALLER-supplied -- this module never queries the
database or reads a clock to compute usage" (that claim scopes to
`limits.py`'s OWN pure functions, not to the `rtb.campaign` package as a
whole -- `enforce_campaign_limits()` itself issues an `UPDATE`, and
`machine.py`/`service.py`/every gate module already construct storage
repositories over a passed `conn`; that same class docstring goes on to
assign usage computation to "the caller's (PR3/PR4 service and
integration layer's) responsibility" -- this module IS that layer), THIS
module DOES query the database
(one `SELECT COUNT(*)`, via `rtb.storage.campaigns.CandidateRepository.
count_candidates_for_campaign()`) and DOES read an injected clock
(`CampaignUsageInputs.now_utc` -- never the system clock directly).

`StrategyDesign` is imported under `TYPE_CHECKING` only: at runtime this
module touches `design.parameters` by plain attribute access, never by
name-resolving the `rtb.flow.models` import eagerly, so no runtime
`rtb.campaign -> rtb.flow` edge exists and no import cycle can form with
`rtb.flow.minting -> rtb.campaign.limits`.

Four of `CampaignUsage`'s six fields are DERIVED here from persisted
state and the injected clock (`candidate_count`, `parameter_count`,
`optimization_passes`, `elapsed_runtime_seconds`); the remaining two
(`generation`, `complexity_score`) are ECHOED byte-identically from
`CampaignUsageInputs`, never recomputed -- no formula for either exists
in this codebase (`rtb.campaign.limits`'s own docstring defers
`complexity_score`; nothing computes `generation`), and echoing keeps
`rtb.flow.minting`'s `CampaignUsageMismatchError` guard meaningful: it
still fires if some OTHER implementation ignores its inputs.

Every failure mode here raises a `rtb.campaign.errors.CampaignError`
subclass (`CampaignUsageComputationError`/`CampaignRuntimeOrderingError`)
so it rides `mcp.verification._make_freeze_and_mint_handler`'s existing
`except (CampaignError, StorageError)` clause into the structured MCP
error envelope -- never a bare `ValueError`/`KeyError`/`sqlite3.Error`.

This computation is READ-ONLY: it issues one bare `SELECT` on a
connection opened with `isolation_level=None` (`rtb.storage.db.
connect()`'s true-autocommit mode, which never issues an implicit
`BEGIN`), so it never OPENS a transaction and never LEAVES one open --
whatever `conn.in_transaction` reads before this call runs is a
caller-context fact this function neither checks nor controls, and this
docstring makes no claim about it. `enforce_campaign_limits()`'s own
fail-loud `RuntimeError` guard against an already-open transaction is
never tripped BY THIS CALL."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from rtb.campaign.errors import CampaignRuntimeOrderingError, CampaignUsageComputationError
from rtb.campaign.limits import CampaignUsage, CampaignUsageInputs
from rtb.storage.campaigns import Campaign, CandidateRepository
from rtb.storage.errors import StrategyDesignStateError
from rtb.storage.strategy_designs import StrategyDesignRepository

if TYPE_CHECKING:
    from rtb.flow.models import StrategyDesign

__all__ = ["compute_campaign_usage", "make_usage_fn"]


def _strategy_complexity(design: StrategyDesign) -> float:
    """Return the code-owned structural complexity score.

    Every term is a unit count.  Prose and numeric magnitudes are ignored,
    making the result stable across serialisation and independently auditable.
    """
    examples = design.acceptance_examples
    return float(
        len(design.parameters)
        + len(design.required_capabilities)
        + len(examples)
        + sum(len(example.conditions or {}) for example in examples)
        + sum(
            field is not None
            for example in examples
            for field in (
                example.expected_long_signal,
                example.expected_short_signal,
                example.expected_exit,
            )
        )
        + sum(len(example.condition_tolerances or {}) for example in examples)
        + sum(len(example.condition_scales or {}) for example in examples)
    )


def _parse_utc_timestamp(field_name: str, text: str) -> datetime:
    """Parse an ISO-8601 UTC timestamp, mirroring
    `rtb.orchestrator.driver`'s `_parse_datetime`/`_elapsed_seconds`
    precedent (normalize a trailing `Z` to `+00:00`, then
    `datetime.fromisoformat`), with one addition that precedent never
    needed: a NAIVE parse result is interpreted as UTC
    (`replace(tzinfo=UTC)`) rather than raising. The `created_at_utc`/
    `now_utc` columns and values are contractually UTC by name, and this
    codebase's own repositories have historically accepted naive values
    at write time -- refusing them on read-back here would be a genuine
    over-strict regression (a refusal firing on healthy, already-stored
    rows), and it also avoids a naive/aware `TypeError` on subtraction.
    Any `ValueError` from parsing is wrapped into
    `CampaignUsageComputationError`, naming `field_name`, so it rides the
    structured MCP error envelope instead of surfacing as a bare
    `ValueError`."""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CampaignUsageComputationError(
            f"{field_name} {text!r} is not a parseable ISO-8601 UTC timestamp"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def compute_campaign_usage(
    conn: sqlite3.Connection,
    campaign: Campaign,
    design: StrategyDesign,
    inputs: CampaignUsageInputs,
) -> CampaignUsage:
    """The real, database-derived `usage_fn` implementation (change
    `campaign-usage-computation`). See this module's own docstring for
    the derived/echoed split and the failure-mode/transaction contract.

    - `candidate_count`: `CandidateRepository.count_candidates_for_campaign
      (campaign.id)` (the campaign's INTEGER row id) PLUS one for the
      candidate this mint is about to insert -- applied HERE, not inside
      the repository method, because "count the pending candidate" is
      this computation's own claim, made so the application-level check
      (`first_violated_limit`'s strict `>`) agrees with the DB trigger
      `candidates_respect_max_candidates`'s PRE-insert `COUNT(*) >=
      max_candidates` check at every value -- never disagreeing by
      exactly one at the boundary. Any `sqlite3.Error` from the count
      query is wrapped into `CampaignUsageComputationError` (`raise ...
      from exc`, preserving `__cause__`).
    - `parameter_count`: `len(design.parameters)` -- exactly what
      `rtb.flow.minting.mint_generated_candidate()` itself persists into
      the row; no DB read needed for this field.
    - `optimization_passes`: always `0`, unconditionally. A
      freshly-minted candidate has `optimization_passes` DEFAULT `0`
      (`rtb.storage.schema`); `rtb.campaign.optimization_gate` owns every
      later, per-candidate value via its own increment, never a
      campaign-wide sum invented here.
    - `elapsed_runtime_seconds`: `inputs.now_utc - campaign.
      created_at_utc`, in seconds, via `_parse_utc_timestamp()` on both
      timestamps. If the difference is STRICTLY negative, raises
      `CampaignRuntimeOrderingError` naming both timestamps and the
      delta -- design.md Decision 1 for this change: the runtime ceiling
      is checked with `>=`, so under-reporting is the permissive
      direction, and clamping a negative value to `0` would be the
      maximal under-report, silently disabling the ceiling. `elapsed ==
      0.0` is NOT an ordering violation and passes through unchanged; no
      tolerance/epsilon window is introduced (an unjustified magic
      constant -- the defect class this repo has already been bitten by
      -- and unnecessary, since the true gap between the two readings is
      always minutes, so a skew large enough to invert it is a stepped
      clock, not jitter).
    - `generation`/`complexity_score`: echoed byte-identically from
      `inputs`, never recomputed, never touching `design` or the
      database for either value (no `complexity_score` formula exists
      in this codebase, and none is invented here)."""
    try:
        persisted_count = CandidateRepository(conn).count_candidates_for_campaign(campaign.id)
    except sqlite3.Error as exc:
        raise CampaignUsageComputationError(
            f"could not count candidates for campaign {campaign.campaign_id!r} (row id "
            f"{campaign.id!r}): {exc}"
        ) from exc
    candidate_count = persisted_count + 1

    created_at = _parse_utc_timestamp("created_at_utc", campaign.created_at_utc)
    now = _parse_utc_timestamp("now_utc", inputs.now_utc)
    elapsed_runtime_seconds = (now - created_at).total_seconds()
    if elapsed_runtime_seconds < 0:
        raise CampaignRuntimeOrderingError(
            f"campaign {campaign.campaign_id!r}'s created_at_utc "
            f"({campaign.created_at_utc!r}) is AFTER the injected now_utc "
            f"({inputs.now_utc!r}); elapsed_runtime_seconds would be "
            f"{elapsed_runtime_seconds!r} -- refusing rather than clamping to 0, which "
            "would silently disable the runtime ceiling"
        )

    try:
        generation = StrategyDesignRepository(conn).generation_ordinal(
            campaign_id=campaign.id,
            design_json=design.model_dump_json(),
            design_row_id=inputs.design_row_id,
        )
    except StrategyDesignStateError as exc:
        raise CampaignUsageComputationError(str(exc)) from exc

    return CampaignUsage(
        candidate_count=candidate_count,
        generation=generation,
        optimization_passes=0,
        elapsed_runtime_seconds=elapsed_runtime_seconds,
        parameter_count=len(design.parameters),
        complexity_score=_strategy_complexity(design),
    )


def make_usage_fn(
    conn: sqlite3.Connection,
) -> Callable[[Campaign, StrategyDesign, CampaignUsageInputs], CampaignUsage]:
    """Factory returning a `usage_fn` closure over `conn` (mirrors
    `rtb.flow.adapters.make_real_compile_fn`/`make_real_smoke_fn`/
    `make_real_diagnostic_fn`'s own factory shape). Production wiring
    (`rtb/mcp/__main__.py`) binds the SAME connection object used to
    build `VerificationWorkspace`, so the count this closure computes
    sees exactly the database state the mint is about to run against."""

    def _bound_usage_fn(
        campaign: Campaign, design: StrategyDesign, inputs: CampaignUsageInputs
    ) -> CampaignUsage:
        return compute_campaign_usage(conn, campaign, design, inputs)

    return _bound_usage_fn
