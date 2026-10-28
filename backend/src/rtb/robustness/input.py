"""Deal input extraction and seed derivation (Phase 5 slice 1, task 3.1).

`extract_pnl_series()` turns a candidate's already-stored per-deal
sequence into a `PnLSeries` -- fail-closed on any degraded/empty/
insufficient input (spec `monte-carlo-robustness`, requirement
"Fail-Closed on Degraded or Insufficient Deal Input"). The input unit
is paired-trade net P&L (`Trade.profit + Trade.commission +
Trade.swap`) from `rtb.analytics.pairing.pair_deals()` -- a `Trade` is
the atomic realized-P&L event, and pairing carries the degraded signal
(design decision "Input unit = paired-trade net P&L ... rejected
per-deal out-profits").

`derive_seed()` uses `hashlib.sha256` -- NEVER the builtin `hash()`,
which is salted per-process (`PYTHONHASHSEED`) and therefore NOT
reproducible across processes, or even across separate runs of the
SAME process (design decision GOTCHA: "Builtin hash() is salted
per-process -> NOT reproducible; hashlib is stable across processes").

The two components are length-prefixed before hashing (Judgment Day
suggestion fix), NOT joined with a bare `f"{campaign_id}:{candidate_id}"`
separator: a `:` inside either id would otherwise let two distinct
pairs collide on the same hashed payload -- e.g. `("a:b", "c")` and
`("a", "b:c")` both used to hash `"a:b:c"`. Still `hashlib.sha256`,
still `int.from_bytes(digest[:8], byteorder="big")` -- only the bytes
being hashed changed.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from dataclasses import dataclass

from rtb.analytics.pairing import pair_deals
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.conversion import ConversionEvidence
from rtb.robustness.costs import (
    CostCoverageError,
    CostExposure,
    CostFacts,
    bind_cost_exposure,
    cost_facts_from_profile,
)
from rtb.robustness.errors import (
    DegradedInputError,
    EmptyInputError,
    InsufficientTradesError,
    UnevidencedCapitalError,
)
from rtb.storage.repositories import Deal

__all__ = [
    "PnLSeries",
    "cost_facts_for_campaign",
    "cost_inputs_for_evaluation",
    "derive_seed",
    "extract_pnl_series",
    "opening_balance_for",
]


@dataclass(frozen=True, slots=True)
class PnLSeries:
    """One candidate's paired-trade net P&L series plus the starting
    balance its equity curve is built from."""

    net_pnl: tuple[float, ...]
    starting_balance: float
    # Present exactly when the config declares a cost stress: the per-trade
    # exposure aligned with `net_pnl`. Absent stays absent, so legacy series
    # and their input hashes are unchanged.
    cost_exposure: CostExposure | None = None


def derive_seed(campaign_id: str, candidate_id: str) -> int:
    """Deterministic seed derivation, stable across processes and
    across separate runs of the same process (design decision "Seed
    derivation = int.from_bytes(sha256(...).digest()[:8])", collision
    fix per module docstring: each component is length-prefixed before
    hashing, instead of joined with a bare `:` separator, so a `:`
    inside `campaign_id` or `candidate_id` cannot make two distinct
    `(campaign_id, candidate_id)` pairs derive the same seed).
    Config-overridable -- callers may set `MonteCarloConfig.seed`
    directly instead of deriving it here."""
    digest = hashlib.sha256(_length_prefixed(campaign_id) + _length_prefixed(candidate_id)).digest()
    return int.from_bytes(digest[:8], byteorder="big")


def _length_prefixed(component: str) -> bytes:
    """UTF-8-encode `component` and prefix it with its own byte
    length as a fixed-width 8-byte big-endian integer -- makes the
    concatenation of two length-prefixed components unambiguous
    (collision-resistant), unlike a bare separator-joined string."""
    encoded = component.encode()
    return len(encoded).to_bytes(8, byteorder="big") + encoded


def extract_pnl_series(
    deals: Sequence[Deal],
    config: MonteCarloConfig,
    *,
    opening_balance: float | None = None,
    cost_facts: CostFacts | None = None,
    cost_conversion: ConversionEvidence | None = None,
) -> PnLSeries:
    """Extract a `PnLSeries` from `deals`, fail-closed.

    Raises `EmptyInputError` if `deals` is empty, `DegradedInputError`
    if `rtb.analytics.pairing.pair_deals()` reports `pairing_ok=False`,
    and `InsufficientTradesError` if fewer than `config.min_trades`
    trades were paired. Never returns a partial result on any of these
    paths.

    `starting_balance` is derived from the leading `type='balance'`
    deal row (the initial deposit) when the FIRST deal by `seq` is a
    balance row; otherwise `config.starting_balance` is used as-is
    (design open question, resolved: "derived from the leading
    balance deal row ... when available, else required in config").

    Under a declared `config.cost_stress`, `cost_facts` (the campaign's bound
    profile facts, see `cost_facts_for_campaign()`) are required and the
    per-trade exposure is bound here, once; missing facts or coverage raise
    `CostCoverageError`. Without a declaration `cost_facts` is not consulted.
    `cost_conversion` is the historical conversion evidence an unequal
    profit/account currency needs (`bind_cost_exposure`); absent, such a
    stress is refused exactly as before.
    """
    if not deals:
        raise EmptyInputError("no deals supplied -- nothing to resample")

    pairing_result = pair_deals(deals)
    if not pairing_result.pairing_ok:
        raise DegradedInputError(
            "deal pairing is degraded (ambiguous_deal_count="
            f"{pairing_result.ambiguous_deal_count}) -- refusing to run Monte Carlo "
            "over an incomplete trade sequence"
        )

    trades = pairing_result.trades
    if len(trades) < config.min_trades:
        raise InsufficientTradesError(
            f"only {len(trades)} paired trades available, need >= {config.min_trades}"
        )

    net_pnl = tuple(trade.profit + trade.commission + trade.swap for trade in trades)
    if not all(math.isfinite(value) for value in net_pnl):
        raise DegradedInputError(
            "paired-trade net P&L contains a non-finite value (NaN/inf) -- refusing to "
            "run Monte Carlo over a degraded trade sequence (fail-closed, FIX 3)"
        )

    starting_balance = _resolve_starting_balance(deals, config, opening_balance)
    if not math.isfinite(starting_balance) or starting_balance <= 0.0:
        raise DegradedInputError(
            f"resolved starting_balance {starting_balance!r} is not a finite positive "
            "value -- refusing to run Monte Carlo over a degraded starting balance "
            "(fail-closed, FIX 3)"
        )
    if config.cost_stress is None:
        if cost_conversion is not None:
            raise CostCoverageError(
                "conversion evidence was supplied but no cost stress is declared; it would "
                "never be used"
            )
        return PnLSeries(net_pnl=net_pnl, starting_balance=starting_balance)
    if cost_facts is None:
        raise CostCoverageError(
            "a declared cost stress needs the campaign's bound execution profile facts; "
            "none were supplied"
        )
    exposure = bind_cost_exposure(
        trades, config.cost_stress, cost_facts, conversion=cost_conversion
    )
    return PnLSeries(net_pnl=net_pnl, starting_balance=starting_balance, cost_exposure=exposure)


def cost_facts_for_campaign(
    conn: object, campaign_row_id: int, config: MonteCarloConfig
) -> CostFacts | None:
    """The bound profile's cost facts when `config` declares a stress, else None.

    Reads the campaign's immutable profile binding; it never captures, guesses
    or contacts a terminal. An unbound or unreadable profile is a coverage
    refusal (`CostCoverageError`).
    """
    if config.cost_stress is None:
        return None
    projection = _bound_profile_projection(conn, campaign_row_id)
    return cost_facts_from_profile(
        projection.runtime_profile, profile_sha256=projection.campaign_profile_sha256
    )


def _bound_profile_projection(conn: object, campaign_row_id: int):
    """The campaign's immutable bound profile projection, or a coverage refusal."""
    from rtb.storage.campaigns import ExecutionProfileRepository

    profiles = ExecutionProfileRepository(conn)
    try:
        binding = profiles.project_for_campaign(campaign_row_id)
        if binding.profile_id is None:
            raise CostCoverageError(
                "the campaign has no bound execution profile; a declared cost stress "
                "cannot be applied"
            )
        return profiles.runtime_projection(binding.profile_id)
    except (KeyError, TypeError, ValueError) as exc:
        raise CostCoverageError(
            f"the campaign's bound execution profile is unreadable: {exc}"
        ) from exc


def _row_id(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise TypeError(f"{name} must be a positive integer row id, got {value!r}")
    return value


def cost_inputs_for_evaluation(
    conn: object,
    campaign_row_id: int,
    config: MonteCarloConfig,
    *,
    candidate_row_id: int,
    backtest_id: int,
    authority: object | None = None,
) -> tuple[CostFacts | None, ConversionEvidence | None]:
    """Cost facts and conversion evidence for one evaluated Monte Carlo input (FX3).

    The single source for the driver measurement, the driver reload and the gate
    re-derive, each passing the candidate and the `sensitivity_stage(0)` baseline
    it already selected. Returns what `extract_pnl_series` needs:

    - no declared cost stress: `(None, None)`;
    - profit currency equal to the account currency: `(cost_facts_for_campaign
      facts, None)`, the prior path exactly, with no conversion or authority read;
    - unequal currencies: the facts plus the authenticated exact-close evidence
      bound to this candidate and backtest (`rtb.storage.cost_conversion`). A
      missing authority or binding is a `CostCoverageError` naming the input and
      the capture it needs -- never an empty, default or current rate.

    Identity is checked, not assumed: the candidate must belong to the campaign
    and the backtest must be its `sensitivity_stage(0)` baseline, else
    `ValueError` (a caller invariant, deliberately not a coverage refusal).
    """
    _row_id("campaign_row_id", campaign_row_id)
    _row_id("candidate_row_id", candidate_row_id)
    _row_id("backtest_id", backtest_id)
    if authority is not None and not (
        callable(getattr(authority, "verify", None)) and callable(getattr(authority, "sign", None))
    ):
        raise TypeError("authority must be an evidence authority (sign/verify)")
    if config.cost_stress is None:
        return None, None
    from rtb.sensitivity.models import sensitivity_stage
    from rtb.storage.campaigns import CandidateBacktestRepository

    owner = conn.execute(  # type: ignore[attr-defined]
        "SELECT campaign_id, candidate_id FROM candidates WHERE id = ?", (candidate_row_id,)
    ).fetchone()
    if owner is None or owner[0] != campaign_row_id:
        raise ValueError(
            f"candidate row {candidate_row_id} does not belong to campaign row {campaign_row_id}"
        )
    baseline = CandidateBacktestRepository(conn).get(candidate_row_id, sensitivity_stage(0))
    if baseline != backtest_id:
        raise ValueError(
            f"backtest {backtest_id} is not candidate {owner[1]!r}'s sensitivity_stage(0) "
            f"baseline {baseline!r}"
        )
    projection = _bound_profile_projection(conn, campaign_row_id)
    profile = projection.runtime_profile
    if getattr(profile, "currency_profit", None) == getattr(profile, "currency", None):
        return cost_facts_for_campaign(conn, campaign_row_id, config), None
    facts = cost_facts_from_profile(
        profile,
        profile_sha256=projection.campaign_profile_sha256,
        allow_currency_conversion=True,
    )
    if authority is None:
        from rtb.storage.evidence import load_professional_evidence_authority

        authority = load_professional_evidence_authority()
    if authority is None:
        raise CostCoverageError(
            f"candidate {owner[1]!r} backtest {backtest_id}: no professional evidence "
            "authority is available to authenticate its conversion evidence; configure the "
            "authority and capture the exact-close conversion evidence for this evaluated "
            "input before Monte Carlo can run"
        )
    from rtb.storage.cost_conversion import load_bound_evidence

    evidence = load_bound_evidence(
        conn, candidate_id=candidate_row_id, backtest_id=backtest_id, authority=authority
    )
    if evidence is None:
        raise CostCoverageError(
            f"candidate {owner[1]!r} backtest {backtest_id}: profit currency "
            f"{facts.currency_profit!r} differs from account currency "
            f"{facts.account_currency!r} and no exact-close conversion evidence is bound; "
            "capture it for this evaluated input before Monte Carlo can run"
        )
    return facts, evidence


def opening_balance_for(conn: object, backtest_id: int) -> float | None:
    """The backtest's recorded opening balance (`backtest_openings`), if any.

    A real MT5 report keeps its leading deposit row OUT of the deals and
    `ingest_report()` persists it as this pair instead, so this is the
    evidenced starting capital a declared risk policy is measured against.
    """
    from rtb.storage.repositories import BacktestOpeningRepository

    opening = BacktestOpeningRepository(conn).get(backtest_id)
    return None if opening is None else opening.opening_balance


def _resolve_starting_balance(
    deals: Sequence[Deal], config: MonteCarloConfig, opening_balance: float | None = None
) -> float:
    """The leading deal by `seq` -- if it is a `type='balance'` row,
    it IS the initial deposit, so its own `balance` column (or
    `profit`, when `balance` was not recorded) already equals the
    starting balance. Otherwise fall back to `config.starting_balance`,
    EXCEPT under a declared risk policy: its percentages are of the recorded
    capital, so an inferred amount is refused rather than applied."""
    leading = min(deals, key=lambda deal: deal.seq)
    if leading.type == "balance":
        deposit = float(leading.balance) if leading.balance is not None else float(leading.profit)
        # Two records of the same capital must agree; under a declared policy a
        # disagreement is refused rather than resolved by picking one silently.
        if (
            config.risk_policy is not None
            and opening_balance is not None
            and not math.isclose(deposit, float(opening_balance), rel_tol=0.0, abs_tol=1e-9)
        ):
            raise UnevidencedCapitalError(
                f"the leading deposit row ({deposit!r}) and the backtest's recorded opening "
                f"balance ({opening_balance!r}) disagree; refusing to choose a capital"
            )
        return deposit
    if config.risk_policy is not None:
        # Under a declared policy the recorded opening pair is the evidence;
        # an absent or unusable one is refused, never replaced by the fallback.
        if (
            isinstance(opening_balance, int | float)
            and not isinstance(opening_balance, bool)
            and math.isfinite(opening_balance)
            and opening_balance > 0.0
        ):
            return float(opening_balance)
        raise UnevidencedCapitalError(
            "the deals record no leading balance (deposit) row and the backtest has no "
            "usable recorded opening balance; a declared risk policy is never measured "
            "against the configured starting_balance fallback"
        )
    # Legacy (no declared policy): unchanged, the recorded opening is not consulted,
    # so absent-policy series and their persisted evidence stay byte-identical.
    return config.starting_balance
