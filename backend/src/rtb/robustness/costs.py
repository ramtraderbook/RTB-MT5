"""Declared adverse cost stress for Monte Carlo (T3b).

A campaign may pin a versioned, sourced `MonteCarloCostStress`. It is a bounded
ECONOMIC approximation, not a reconstruction of historical spreads or swaps:

- the tester's recorded swap stays inside each trade's original net P&L and is
  never stressed, credited or improved;
- the stress SUBTRACTS an additional adverse amount per trade: extra spread
  points converted to account cash, plus an extra account-currency charge per
  lot and charge-night;
- a charge-night is an actual crossing of the declared server-clock cutoff
  (`entry < cutoff <= exit`), weighted by the declared multiplier of the server
  weekday on which that cutoff occurs. A date difference is never the test.

Nothing has a default. Every range, the calendar, the source, the observation
time and the validity period are declared by the operator, and an explicit
zero is a declared value, never a missing one. The instrument facts used to
convert points into cash come from the campaign's bound execution profile
(current native observations, T3a); a missing or unsupported fact refuses the
input with `CostCoverageError` instead of guessing.

Deal times are naive broker-server time: `rtb.native_report` parses the
report's own Time column and `rtb.storage.ingest` stores it as-is. They are
compared with the cutoff in that same domain, and every entry, exit and counted
cutoff is checked against the bound `BrokerClock`, so a nonexistent or
ambiguous local time is refused rather than relabelled.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from datetime import UTC, date, datetime, time, timedelta

from rtb.broker_clock import BrokerClock, broker_local_to_utc
from rtb.robustness.conversion import (
    CONVERSION_POLICY,
    MAX_SESSION_GAP_QUOTE_AGE_SECONDS,
    ConversionEvidence,
    ConversionEvidenceError,
    leg_rate,
    resolve_conversion_route,
    utc_text,
)
from rtb.robustness.errors import DegradedInputError, RobustnessError

__all__ = [
    "CLOCK_BASIS_BROKER_SERVER",
    "COST_STRESS_LIMITATIONS",
    "CONVERSION_LIMITATIONS",
    "MONTE_CARLO_COST_STRESS_VERSION",
    "SUPPORTED_SPREAD_CALC_MODES",
    "CostConversion",
    "CostCoverageError",
    "CostExposure",
    "CostFacts",
    "MonteCarloCostStress",
    "bind_cost_exposure",
    "cost_facts_from_profile",
    "monte_carlo_window_utc",
    "parse_cost_stress",
    "require_cost_preparation",
]

MONTE_CARLO_COST_STRESS_VERSION = 1
"""The only declared cost-stress version this codebase evaluates."""

CLOCK_BASIS_BROKER_SERVER = "broker_server"
"""The only supported cutoff clock: the broker-server time deals are stored in."""

SUPPORTED_SPREAD_CALC_MODES = frozenset({0, 2, 3, 4, 5})
"""`SYMBOL_CALC_MODE_FOREX`, `CFD`, `CFDINDEX`, `CFDLEVERAGE` and
`FOREX_NO_LEVERAGE`: modes whose profit is `price difference x contract size x
volume` in the profit currency. Futures, exchange and other modes are refused."""

COST_STRESS_LIMITATIONS = (
    "historical_swap_kept_in_net_pnl",
    "additional_adverse_cost_only",
    "spread_charged_once_per_trade",
    "cutoff_in_broker_server_time",
    "broker_holidays_and_exceptions_not_modelled",
    "current_instrument_facts_not_historical",
    "not_a_historical_reconstruction",
    "no_additional_tester_runs",
)
"""Fixed model limitations retained with every stressed result."""

CONVERSION_LIMITATIONS = (
    "extra_spread_converted_at_close_quote_only",
    "quote_freshness_limit_not_tick_completeness",
    "net_pnl_and_account_currency_swap_not_converted",
)
"""Added to the limitations of a result whose extra spread was converted."""

_CUTOFF = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_UTC_INSTANT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class CostCoverageError(DegradedInputError):
    """The declared cost stress cannot be applied to this input.

    A configuration/input coverage refusal, never a statistical strategy FAIL.
    A `DegradedInputError` subclass, so every existing fail-closed catcher keeps
    refusing it without mutation."""


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _canonical_text(name: str, value: object) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise RobustnessError(
            f"MonteCarloCostStress.{name} must be non-empty canonical text, got {value!r}"
        )
    return value


def _range(name: str, low: object, high: object) -> None:
    for label, value in ((f"{name}_min", low), (f"{name}_max", high)):
        if not _is_number(value) or not math.isfinite(value) or value < 0.0:
            raise RobustnessError(
                f"MonteCarloCostStress.{label} must be a finite number >= 0, got {value!r}"
            )
    if low > high:  # type: ignore[operator]
        raise RobustnessError(
            f"MonteCarloCostStress.{name}_min must not exceed {name}_max, got {low!r} > {high!r}"
        )


def _server_date(name: str, value: object) -> date:
    text = _canonical_text(name, value)
    try:
        if not _DATE.match(text):
            raise ValueError(text)
        return date.fromisoformat(text)
    except ValueError as exc:
        raise RobustnessError(
            f"MonteCarloCostStress.{name} must be a YYYY-MM-DD server date, got {value!r}"
        ) from exc


@dataclass(frozen=True, slots=True)
class MonteCarloCostStress:
    """A declared, versioned, sourced additional adverse cost (T3b).

    `account_currency` names the currency every cash amount is in.
    `spread_extra_points_*` are ADDITIONAL adverse points (not the total
    spread), charged once per trade. `swap_extra_per_lot_night_*` is an
    additional account-currency charge per lot and charge-night.
    `cutoff_weekday_multipliers` lists Monday..Sunday: the weight of a cutoff
    that occurs on that server weekday (0 declares a no-charge day).
    `valid_from`/`valid_to` are the inclusive server dates the declaration
    covers; every trade must lie inside them.
    """

    version: int
    account_currency: str
    spread_extra_points_min: float
    spread_extra_points_max: float
    swap_extra_per_lot_night_min: float
    swap_extra_per_lot_night_max: float
    clock_basis: str
    rollover_cutoff: str
    cutoff_weekday_multipliers: tuple[int, ...]
    valid_from: str
    valid_to: str
    source: str
    observed_at_utc: str

    def __post_init__(self) -> None:
        if (
            isinstance(self.version, bool)
            or not isinstance(self.version, int)
            or self.version != MONTE_CARLO_COST_STRESS_VERSION
        ):
            raise RobustnessError(
                f"MonteCarloCostStress.version must be {MONTE_CARLO_COST_STRESS_VERSION}, "
                f"got {self.version!r} -- an unknown cost-stress version is never evaluated"
            )
        _canonical_text("account_currency", self.account_currency)
        _range("spread_extra_points", self.spread_extra_points_min, self.spread_extra_points_max)
        _range(
            "swap_extra_per_lot_night",
            self.swap_extra_per_lot_night_min,
            self.swap_extra_per_lot_night_max,
        )
        if self.clock_basis != CLOCK_BASIS_BROKER_SERVER:
            raise RobustnessError(
                f"MonteCarloCostStress.clock_basis must be {CLOCK_BASIS_BROKER_SERVER!r} "
                f"(the clock deals are recorded in), got {self.clock_basis!r}"
            )
        if not isinstance(self.rollover_cutoff, str) or not _CUTOFF.match(self.rollover_cutoff):
            raise RobustnessError(
                "MonteCarloCostStress.rollover_cutoff must be an HH:MM server time, got "
                f"{self.rollover_cutoff!r}"
            )
        multipliers = self.cutoff_weekday_multipliers
        if not isinstance(multipliers, list | tuple) or len(multipliers) != 7 or any(
            isinstance(item, bool) or not isinstance(item, int) or item < 0
            for item in multipliers
        ):
            raise RobustnessError(
                "MonteCarloCostStress.cutoff_weekday_multipliers must list seven integer "
                f"weights >= 0 for Monday..Sunday, got {multipliers!r}"
            )
        object.__setattr__(self, "cutoff_weekday_multipliers", tuple(multipliers))
        if _server_date("valid_from", self.valid_from) > _server_date("valid_to", self.valid_to):
            raise RobustnessError("MonteCarloCostStress.valid_from must not follow valid_to")
        _canonical_text("source", self.source)
        observed = _canonical_text("observed_at_utc", self.observed_at_utc)
        try:
            if not _UTC_INSTANT.match(observed):
                raise ValueError(observed)
            datetime.fromisoformat(observed[:-1])
        except ValueError as exc:
            raise RobustnessError(
                "MonteCarloCostStress.observed_at_utc must be a YYYY-MM-DDTHH:MM:SSZ UTC "
                f"instant, got {observed!r}"
            ) from exc

    def document(self) -> dict[str, object]:
        """The declaration as canonical JSON-ready values (multipliers as a list)."""
        values: dict[str, object] = {item.name: getattr(self, item.name) for item in fields(self)}
        values["cutoff_weekday_multipliers"] = list(self.cutoff_weekday_multipliers)
        return values


def parse_cost_stress(raw: Mapping[object, object]) -> MonteCarloCostStress:
    """Strict decoding: the version first, then the exact key set."""
    names = {item.name for item in fields(MonteCarloCostStress)}
    if "version" in raw and raw["version"] != MONTE_CARLO_COST_STRESS_VERSION:
        raise RobustnessError(
            f"MonteCarloConfig.cost_stress version {raw['version']!r} is not supported "
            f"(only version {MONTE_CARLO_COST_STRESS_VERSION})"
        )
    missing = sorted(names - set(raw))
    unknown = sorted(str(key) for key in set(raw) - names)
    if missing or unknown:
        raise RobustnessError(
            "MonteCarloConfig.cost_stress must declare every value explicitly -- "
            f"missing {missing!r}, unknown {unknown!r}"
        )
    return MonteCarloCostStress(**{name: raw[name] for name in names})


@dataclass(frozen=True, slots=True)
class CostFacts:
    """The bound profile's facts used to convert points into account cash."""

    profile_sha256: str
    account_currency: str
    symbol: str
    symbol_suffix: str
    trade_calc_mode: int
    currency_profit: str
    point: float
    contract_size: float
    clock_reference: str

    def document(self) -> dict[str, object]:
        return {item.name: getattr(self, item.name) for item in fields(self)}


def cost_facts_from_profile(
    profile: object, *, profile_sha256: str, allow_currency_conversion: bool = False
) -> CostFacts:
    """Read and check the captured facts a declared stress needs.

    Refuses, with `CostCoverageError`, a missing fact, an unsupported calc
    mode, or a profit currency different from the account currency. The facts
    are current observations; they convert units, they never prove history.

    `allow_currency_conversion=True` is only for a caller that will supply
    historical conversion evidence to `bind_cost_exposure`; that binding then
    refuses unequal currencies without it. Every default caller still refuses.
    """
    for name in ("trade_calc_mode", "currency_profit"):
        if getattr(profile, name, None) is None:
            raise CostCoverageError(
                f"the bound execution profile has no captured {name}; a declared cost "
                "stress cannot convert spread points to account cash without it"
            )
    mode = profile.trade_calc_mode  # type: ignore[attr-defined]
    if mode not in SUPPORTED_SPREAD_CALC_MODES:
        raise CostCoverageError(
            f"the bound profile's trade_calc_mode {mode!r} is not a supported linear calc "
            f"mode {sorted(SUPPORTED_SPREAD_CALC_MODES)!r}; no fallback conversion is applied"
        )
    account = profile.currency  # type: ignore[attr-defined]
    if profile.currency_profit != account and not allow_currency_conversion:  # type: ignore[attr-defined]
        raise CostCoverageError(
            f"the bound profile's profit currency {profile.currency_profit!r} differs from "  # type: ignore[attr-defined]
            f"the account currency {account!r}; no currency conversion is evidenced"
        )
    point = profile.point  # type: ignore[attr-defined]
    contract = profile.contract_size  # type: ignore[attr-defined]
    for name, value in (("point", point), ("contract_size", contract)):
        if not _is_number(value) or not math.isfinite(value) or value <= 0.0:
            raise CostCoverageError(f"the bound profile's {name} {value!r} is not usable")
    try:
        clock = profile.clock  # type: ignore[attr-defined]
    except (AttributeError, ValueError) as exc:
        raise CostCoverageError("the bound profile has no usable broker clock") from exc
    return CostFacts(
        profile_sha256=profile_sha256,
        account_currency=account,
        symbol=profile.symbol,  # type: ignore[attr-defined]
        symbol_suffix=profile.symbol_suffix,  # type: ignore[attr-defined]
        trade_calc_mode=mode,
        currency_profit=profile.currency_profit,  # type: ignore[attr-defined]
        point=float(point),
        contract_size=float(contract),
        clock_reference=clock.reference(),
    )


@dataclass(frozen=True, slots=True)
class CostConversion:
    """The historical conversion applied to each trade's extra spread cash.

    `trades[i]` is the close instant (UTC), the rate in account currency per
    unit of profit currency, and every leg's selected quote. Retained so the
    exact conversion can be reproduced; nothing here is recomputed later."""

    evidence_sha256: str
    route: tuple[dict[str, object], ...]
    trades: tuple[dict[str, object], ...]
    session_gap: bool = False

    def document(self) -> dict[str, object]:
        return {
            "evidence_sha256": self.evidence_sha256,
            "policy": ({**CONVERSION_POLICY,
                        "quote": "latest_at_or_before_close_or_session_gap",
                        "max_session_gap_quote_age_seconds": MAX_SESSION_GAP_QUOTE_AGE_SECONDS}
                       if self.session_gap else dict(CONVERSION_POLICY)),
            "route": [dict(leg) for leg in self.route],
            "trades": [dict(trade) for trade in self.trades],
        }

    def summary(self) -> dict[str, object]:
        """The retained-result record: the full document plus a trade count."""
        return {**self.document(), "converted_trades": len(self.trades)}


@dataclass(frozen=True, slots=True)
class CostExposure:
    """Per-trade, precomputed stress exposure, aligned with `net_pnl`.

    `spread_cash_per_point` is `point x contract_size x volume` in account
    currency (times the close-time rate when `conversion` is present);
    `charge_nights` the weighted cutoff crossings; `swap_lot_charge_nights`
    `volume x charge_nights`. Computed once, never per simulation. An absent
    `conversion` is omitted from the document, keeping legacy bytes."""

    facts: CostFacts
    spread_cash_per_point: tuple[float, ...]
    charge_nights: tuple[int, ...]
    swap_lot_charge_nights: tuple[float, ...]
    conversion: CostConversion | None = None

    def document(self) -> dict[str, object]:
        document: dict[str, object] = {
            "facts": self.facts.document(),
            "spread_cash_per_point": list(self.spread_cash_per_point),
            "charge_nights": list(self.charge_nights),
            "swap_lot_charge_nights": list(self.swap_lot_charge_nights),
        }
        if self.conversion is not None:
            document["conversion"] = self.conversion.document()
        return document


def _server_time(value: object, clock: BrokerClock, label: str) -> datetime:
    try:
        local = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        local = None
    if local is None or local.tzinfo is not None:
        raise CostCoverageError(
            f"trade {label} time {value!r} is not a naive broker-server time"
        )
    _check_clock(local, clock, f"trade {label} time")
    return local


def _check_clock(local: datetime, clock: BrokerClock, label: str) -> None:
    try:
        broker_local_to_utc(local, clock)
    except ValueError as exc:
        raise CostCoverageError(f"{label} {local.isoformat()}: {exc}") from exc


def _charge_nights(
    entry: datetime, exit_: datetime, stress: MonteCarloCostStress, clock: BrokerClock
) -> int:
    cutoff = time.fromisoformat(stress.rollover_cutoff)
    total = 0
    day = entry.date()
    while day <= exit_.date():
        instant = datetime.combine(day, cutoff)
        if entry < instant <= exit_:
            _check_clock(instant, clock, "rollover cutoff")
            total += stress.cutoff_weekday_multipliers[day.weekday()]
        day += timedelta(days=1)
    return total


def _require_account_currency(stress: MonteCarloCostStress, facts: CostFacts) -> None:
    if stress.account_currency != facts.account_currency:
        raise CostCoverageError(
            f"the declared account currency {stress.account_currency!r} differs from the "
            f"bound profile's account currency {facts.account_currency!r}"
        )


def monte_carlo_window_utc(
    train_start_utc: str, train_end_utc: str, oos_start_utc: str
) -> tuple[datetime, datetime]:
    """The UTC instants Monte Carlo evidence is measured over: `[from, to)`.

    The same day range `rtb.campaign.montecarlo_gate` binds the sensitivity
    baseline to -- from the training start date through
    `min(train_end, oos_start - 1 day)` -- as UTC midnights, the end exclusive.
    """
    from rtb.walkforward.folds import parse_utc_date

    first = parse_utc_date(train_start_utc)
    last = min(parse_utc_date(train_end_utc), parse_utc_date(oos_start_utc) - timedelta(days=1))
    start = datetime.combine(first, time(), tzinfo=UTC)
    return start, datetime.combine(last + timedelta(days=1), time(), tzinfo=UTC)


def _broker_server_date(instant: datetime, clock: BrokerClock) -> date:
    return (instant + clock.utc_offset_at(instant)).replace(tzinfo=None).date()


def require_cost_preparation(
    stress: MonteCarloCostStress, facts: CostFacts, window_utc: tuple[datetime, datetime]
) -> None:
    """Preparation check before any evaluation: currency and period coverage.

    `window_utc` is a UTC `[from, to)` interval (see `monte_carlo_window_utc`).
    Its first and last instants are mapped to broker-server dates through the
    bound clock's own offset at each instant -- never relabelled -- and the
    declared validity dates must contain both. Trade times are still checked
    individually when exposure is bound, since an exit can fall after it.
    """
    _require_account_currency(stress, facts)
    start, end = window_utc
    if start.tzinfo is None or end.tzinfo is None or not start < end:
        raise CostCoverageError("the Monte Carlo evaluation window is not a UTC interval")
    try:
        clock = BrokerClock.from_reference(facts.clock_reference)
        first = _broker_server_date(start, clock)
        last = _broker_server_date(end - timedelta(microseconds=1), clock)
    except ValueError as exc:
        raise CostCoverageError(f"the bound broker clock is not usable: {exc}") from exc
    valid_from = date.fromisoformat(stress.valid_from)
    valid_to = date.fromisoformat(stress.valid_to)
    if first < valid_from or last > valid_to:
        raise CostCoverageError(
            f"the declared valid period {stress.valid_from} .. {stress.valid_to} does not "
            f"cover the Monte Carlo window's broker-server dates {first} .. {last}"
        )


def _require_conversion_binding(facts: CostFacts, evidence: ConversionEvidence | None) -> None:
    if facts.currency_profit == facts.account_currency:
        if evidence is not None:
            raise CostCoverageError(
                "the profit and account currencies are the same; no conversion evidence applies"
            )
        return
    if evidence is None:
        raise CostCoverageError(
            f"profit currency {facts.currency_profit!r} differs from account currency "
            f"{facts.account_currency!r} and no historical conversion evidence is bound"
        )
    expected = (facts.profile_sha256, facts.account_currency, facts.currency_profit, facts.symbol)
    actual = (evidence.profile_sha256, evidence.account_currency, evidence.profit_currency,
              evidence.profile_symbol)
    if actual != expected:
        raise CostCoverageError(
            f"the conversion evidence is bound to profile/account/profit/symbol {actual!r}, "
            f"not {expected!r}"
        )


def _converted(
    evidence: ConversionEvidence, route_legs: tuple, close_utc: datetime
) -> tuple[float, dict[str, object]]:
    rate = 1.0
    legs: list[dict[str, object]] = []
    for leg in route_legs:
        quote = evidence.quote_at_or_before(leg.symbol, close_utc)
        step, price = leg_rate(leg, quote)
        rate *= step
        legs.append({"symbol": leg.symbol, "side": leg.side,
                     "quote_time_utc": utc_text(quote.time), "price": price})
    return rate, {"close_utc": utc_text(close_utc), "rate": rate, "legs": legs}


def bind_cost_exposure(
    trades: Sequence[object],
    stress: MonteCarloCostStress,
    facts: CostFacts,
    *,
    conversion: ConversionEvidence | None = None,
) -> CostExposure:
    """Bind one declared stress to the paired trades, fail-closed on coverage.

    With unequal profit and account currencies, `conversion` is required: each
    trade's extra spread cash is converted with the historical quote in effect
    at its close (`rtb.robustness.conversion`). Net P&L and the declared
    account-currency swap charge are never converted.
    """
    _require_account_currency(stress, facts)
    _require_conversion_binding(facts, conversion)
    clock = BrokerClock.from_reference(facts.clock_reference)
    route = None
    if conversion is not None:
        try:
            route = resolve_conversion_route(conversion, preferred_suffix=facts.symbol_suffix)
        except ConversionEvidenceError as exc:
            raise CostCoverageError(str(exc)) from exc
    if conversion is not None and conversion.session_gap_closes:
        exact_closes = {broker_local_to_utc(trade.exit_time, clock) for trade in trades}
        route_symbols = {leg.symbol for leg in route.legs}
        if any(symbol not in route_symbols or not set(entries) <= exact_closes
               for symbol, entries in conversion.session_gap_closes.items()):
            raise CostCoverageError("session-gap close is not an evaluated route close")
    converted: list[dict[str, object]] = []
    first = date.fromisoformat(stress.valid_from)
    last = date.fromisoformat(stress.valid_to)
    symbols = {facts.symbol, facts.symbol + facts.symbol_suffix}
    spread: list[float] = []
    nights: list[int] = []
    lot_nights: list[float] = []
    for trade in trades:
        if trade.symbol not in symbols:  # type: ignore[attr-defined]
            raise CostCoverageError(
                f"trade symbol {trade.symbol!r} is not the bound profile's symbol"  # type: ignore[attr-defined]
            )
        volume = trade.volume  # type: ignore[attr-defined]
        if not _is_number(volume) or not math.isfinite(volume) or volume <= 0.0:
            raise CostCoverageError(f"trade volume {volume!r} is not a positive finite lot")
        entry = _server_time(trade.entry_time, clock, "entry")  # type: ignore[attr-defined]
        exit_ = _server_time(trade.exit_time, clock, "exit")  # type: ignore[attr-defined]
        if entry.date() < first or exit_.date() > last:
            raise CostCoverageError(
                f"trade {entry.isoformat()} -> {exit_.isoformat()} lies outside the declared "
                f"valid period {stress.valid_from} .. {stress.valid_to}"
            )
        weighted = _charge_nights(entry, exit_, stress, clock)
        cash = facts.point * facts.contract_size * float(volume)
        if route is not None:
            try:
                rate, record = _converted(
                    conversion, route.legs, broker_local_to_utc(exit_, clock)  # type: ignore[arg-type]
                )
            except ConversionEvidenceError as exc:
                raise CostCoverageError(str(exc)) from exc
            cash *= rate
            converted.append(record)
        spread.append(cash)
        nights.append(weighted)
        lot_nights.append(float(volume) * weighted)
    return CostExposure(
        facts=facts,
        spread_cash_per_point=tuple(spread),
        charge_nights=tuple(nights),
        swap_lot_charge_nights=tuple(lot_nights),
        conversion=None if route is None else CostConversion(
            evidence_sha256=conversion.sha256,  # type: ignore[union-attr]
            route=tuple(route.document()),
            trades=tuple(converted),
            session_gap=bool(conversion.session_gap_closes),  # type: ignore[union-attr]
        ),
    )
