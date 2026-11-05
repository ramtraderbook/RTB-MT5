"""Historical FX conversion for the declared Monte Carlo cost stress (T2 / FX1).

The declared extra spread is a cost in the instrument's PROFIT currency P.
Paying it from an account in currency A means buying P, so each trade's extra
spread cash is converted with the historical quote in effect at that trade's
CLOSE:

- the latest quote at or before the close instant, never a later, nearest,
  daily-extreme or current one;
- at most `MAX_QUOTE_AGE_SECONDS` (60) old, the same limit for every asset and
  leg. It is a conservative freshness limit on the selected quote, not proof
  that every market tick was observed and not a per-asset setting;
- inside the evidence window only: nothing is carried forward across time the
  evidence does not cover;
- `ask` for a P/A leg (base P, profit A), `1 / bid` for an A/P leg, and the
  product of both legs for a cross through one pivot currency, each leg read
  at the same close instant.

Routes are resolved from OBSERVED instrument metadata (base and profit
currency, calculation mode), never from symbol spelling or an asset table:
one leg before two; a route using the profile's own instrument, then its broker
suffix; for a cross, then the alphabetically first pivot currency. Several valid
pivots are not an ambiguity, they resolve to that documented choice.

Evidence is compact: the instrument facts plus the quotes a capture selected,
bound to one captured profile (`profile_sha256`), its account and profit
currencies and a UTC window, and identified by the sha256 of its canonical
JSON. Storage, capture and admission belong to later units; without evidence an
unequal-currency stress keeps being refused.
"""

from __future__ import annotations

import bisect
import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from rtb.robustness.errors import DegradedInputError

__all__ = [
    "CONVERSION_EVIDENCE_VERSION",
    "CONVERSION_POLICY",
    "FX_ROUTE_CALC_MODES",
    "MAX_QUOTE_AGE_SECONDS",
    "ConversionEvidence",
    "ConversionEvidenceError",
    "ConversionRoute",
    "FxQuote",
    "RouteInstrument",
    "RouteLeg",
    "conversion_evidence_sha256",
    "is_currency_code",
    "observed_route_capability",
    "parse_conversion_evidence",
    "parse_route_capability",
    "resolve_conversion_route",
    "resolve_route_from_instruments",
    "validate_route_capability",
]

CONVERSION_EVIDENCE_VERSION = 1
"""The only conversion-evidence format this codebase evaluates."""

MAX_SESSION_GAP_QUOTE_AGE_SECONDS = 96 * 3600
MAX_QUOTE_AGE_SECONDS = 60
"""Oldest accepted quote, in seconds before the close (60 accepted, 61 refused)."""

CONVERSION_POLICY: dict[str, object] = {
    "version": 1,
    "quote": "latest_at_or_before_close",
    "max_quote_age_seconds": MAX_QUOTE_AGE_SECONDS,
    "pay_profit_currency": "ask_for_profit_base_leg_and_one_over_bid_for_inverse_leg",
    "forward_fill": "none_outside_evidence_window",
}
"""The fixed valuation policy, retained with every converted exposure."""

FX_ROUTE_CALC_MODES = frozenset({0, 5})
"""`SYMBOL_CALC_MODE_FOREX` and `FOREX_NO_LEVERAGE`: instruments whose price is
units of profit currency per unit of base currency. Others are never legs."""

_CURRENCY = re.compile(r"^[A-Z0-9]{3,8}$")
_UTC_INSTANT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_FIELDS = frozenset({
    "version", "profile_sha256", "account_currency", "profit_currency", "profile_symbol",
    "window_from_utc", "window_to_utc", "instruments", "quotes",
})


class ConversionEvidenceError(DegradedInputError):
    """Conversion evidence is malformed, inconsistent or offers no route.

    A coverage refusal like `CostCoverageError`, never a strategy verdict."""


def is_currency_code(value: object) -> bool:
    """Whether `value` is a currency code this module accepts (uppercase, 3-8 chars)."""
    return isinstance(value, str) and bool(_CURRENCY.match(value))


def _text(name: str, value: object) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ConversionEvidenceError(f"conversion evidence {name} must be canonical text")
    return value


def _currency(name: str, value: object) -> str:
    text = _text(name, value)
    if not _CURRENCY.match(text):
        raise ConversionEvidenceError(
            f"conversion evidence {name} {value!r} is not a currency code"
        )
    return text


def _instant(name: str, value: object) -> datetime:
    text = _text(name, value)
    if not _UTC_INSTANT.match(text):
        raise ConversionEvidenceError(
            f"conversion evidence {name} {value!r} is not a canonical UTC instant (…Z)"
        )
    return datetime.fromisoformat(text[:-1]).replace(tzinfo=UTC)


def utc_text(instant: datetime) -> str:
    """Canonical `YYYY-MM-DDTHH:MM:SS[.ffffff]Z` text for an aware instant."""
    return instant.astimezone(UTC).replace(tzinfo=None).isoformat() + "Z"


@dataclass(frozen=True, slots=True)
class RouteInstrument:
    """Observed facts of one instrument that may serve as a conversion leg."""

    symbol: str
    currency_base: str
    currency_profit: str
    trade_calc_mode: int


@dataclass(frozen=True, slots=True)
class FxQuote:
    time: datetime
    bid: float
    ask: float


@dataclass(frozen=True, slots=True)
class RouteLeg:
    """One conversion step; `inverse` legs pay `1 / bid`, direct ones `ask`."""

    instrument: RouteInstrument
    inverse: bool

    @property
    def symbol(self) -> str:
        return self.instrument.symbol

    @property
    def side(self) -> str:
        return "bid_inverse" if self.inverse else "ask"

    def document(self) -> dict[str, object]:
        return {
            "symbol": self.symbol,
            "currency_base": self.instrument.currency_base,
            "currency_profit": self.instrument.currency_profit,
            "side": self.side,
        }


@dataclass(frozen=True, slots=True)
class ConversionRoute:
    legs: tuple[RouteLeg, ...]

    def document(self) -> list[dict[str, object]]:
        return [leg.document() for leg in self.legs]


@dataclass(frozen=True, slots=True)
class ConversionEvidence:
    """Validated, digest-identified conversion evidence for one captured profile."""

    sha256: str
    profile_sha256: str
    account_currency: str
    profit_currency: str
    profile_symbol: str
    window_from: datetime
    window_to: datetime
    instruments: tuple[RouteInstrument, ...]
    quotes: Mapping[str, tuple[FxQuote, ...]]
    session_gap_closes: Mapping[str, frozenset[datetime]] | None = None

    def quote_at_or_before(self, symbol: str, close: datetime) -> FxQuote:
        """The quote in effect at `close`, using logarithmic timestamp lookups.

        Select latest at or before it, fresh and in window, without rebuilding
        a timestamp list for each close.
        """
        if not self.window_from <= close <= self.window_to:
            raise ConversionEvidenceError(
                f"close {utc_text(close)} lies outside the conversion evidence window "
                f"{utc_text(self.window_from)} .. {utc_text(self.window_to)}"
            )
        series = self.quotes.get(symbol, ())
        index = bisect.bisect_right(series, close, key=lambda quote: quote.time) - 1
        if index < 0:
            raise ConversionEvidenceError(
                f"no {symbol} quote at or before close {utc_text(close)}; a later quote is "
                "never used"
            )
        quote = series[index]
        age = close - quote.time
        listed = close in (self.session_gap_closes or {}).get(symbol, ())
        if listed and age <= timedelta(seconds=MAX_QUOTE_AGE_SECONDS):
            raise ConversionEvidenceError("listed session-gap quote is fresh")
        limit = MAX_SESSION_GAP_QUOTE_AGE_SECONDS if listed else MAX_QUOTE_AGE_SECONDS
        if age > timedelta(seconds=limit):
            raise ConversionEvidenceError(
                f"the latest {symbol} quote ({utc_text(quote.time)}) is older than "
                f"{limit} seconds at close {utc_text(close)}"
            )
        return quote


def conversion_evidence_sha256(document: Mapping[str, object]) -> str:
    """sha256 of the evidence document's canonical JSON (sorted keys, no NaN)."""
    try:
        text = json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False,
                          ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise ConversionEvidenceError(f"conversion evidence is not canonical JSON: {exc}") from exc
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _instrument(raw: object) -> RouteInstrument:
    if not isinstance(raw, Mapping) or set(raw) != {
        "symbol", "currency_base", "currency_profit", "trade_calc_mode"
    }:
        raise ConversionEvidenceError(f"conversion evidence instrument {raw!r} is malformed")
    mode = raw["trade_calc_mode"]
    if isinstance(mode, bool) or not isinstance(mode, int):
        raise ConversionEvidenceError(f"instrument trade_calc_mode {mode!r} is not an integer")
    instrument = RouteInstrument(
        symbol=_text("instrument symbol", raw["symbol"]),
        currency_base=_currency("currency_base", raw["currency_base"]),
        currency_profit=_currency("currency_profit", raw["currency_profit"]),
        trade_calc_mode=mode,
    )
    if instrument.currency_base == instrument.currency_profit:
        raise ConversionEvidenceError(
            f"instrument {instrument.symbol} has the same base and profit currency"
        )
    return instrument


def _quotes(symbol: str, raw: object, low: datetime, high: datetime) -> tuple[FxQuote, ...]:
    if not isinstance(raw, Sequence) or isinstance(raw, str | bytes):
        raise ConversionEvidenceError(f"{symbol} quotes must be a list")
    quotes: list[FxQuote] = []
    for item in raw:
        if not isinstance(item, Mapping) or set(item) != {"time_utc", "bid", "ask"}:
            raise ConversionEvidenceError(f"{symbol} quote {item!r} is malformed")
        bid, ask = item["bid"], item["ask"]
        for label, value in (("bid", bid), ("ask", ask)):
            if (isinstance(value, bool) or not isinstance(value, int | float)
                    or not math.isfinite(value) or value <= 0.0):
                raise ConversionEvidenceError(f"{symbol} quote {label} {value!r} is not positive")
        if ask < bid:
            raise ConversionEvidenceError(f"{symbol} quote ask {ask!r} is below bid {bid!r}")
        time = _instant(f"{symbol} quote time_utc", item["time_utc"])
        if not low <= time <= high:
            raise ConversionEvidenceError(
                f"{symbol} quote {item['time_utc']} lies outside the evidence window"
            )
        if quotes and time <= quotes[-1].time:
            raise ConversionEvidenceError(
                f"{symbol} quotes must be strictly increasing in time; {item['time_utc']} "
                "repeats or precedes an earlier quote"
            )
        quotes.append(FxQuote(time=time, bid=float(bid), ask=float(ask)))
    return tuple(quotes)


def parse_conversion_evidence(
    raw: Mapping[str, object], *, expected_sha256: str
) -> ConversionEvidence:
    """Strictly validate `raw` and require its digest to equal `expected_sha256`."""
    if not isinstance(expected_sha256, str) or not _SHA256.match(expected_sha256):
        raise ConversionEvidenceError("expected conversion evidence sha256 is malformed")
    version = raw.get("version") if isinstance(raw, Mapping) else None
    fields = _FIELDS | {"session_gap_closes"} if version == 2 else _FIELDS
    if not isinstance(raw, Mapping) or set(raw) != fields:
        keys = sorted(map(str, raw)) if isinstance(raw, Mapping) else raw
        raise ConversionEvidenceError(f"conversion evidence keys {keys!r} are not the contract")
    actual = conversion_evidence_sha256(raw)
    if actual != expected_sha256:
        raise ConversionEvidenceError(
            f"conversion evidence sha256 {actual} differs from the expected {expected_sha256}"
        )
    if (isinstance(raw["version"], bool) or (raw["version"] != 1
            and (type(raw["version"]) is not int or raw["version"] != 2))):
        raise ConversionEvidenceError(f"conversion evidence version {raw['version']!r} is unknown")
    profile_sha256 = _text("profile_sha256", raw["profile_sha256"])
    if not _SHA256.match(profile_sha256):
        raise ConversionEvidenceError("conversion evidence profile_sha256 is malformed")
    low = _instant("window_from_utc", raw["window_from_utc"])
    high = _instant("window_to_utc", raw["window_to_utc"])
    if low > high:
        raise ConversionEvidenceError("conversion evidence window starts after it ends")
    profit = _currency("profit_currency", raw["profit_currency"])
    profile_symbol = _text("profile_symbol", raw["profile_symbol"])
    if not isinstance(raw["instruments"], Sequence) or isinstance(raw["instruments"], str):
        raise ConversionEvidenceError("conversion evidence instruments must be a list")
    instruments = tuple(_instrument(item) for item in raw["instruments"])
    symbols = [item.symbol for item in instruments]
    if len(set(symbols)) != len(symbols):
        raise ConversionEvidenceError("conversion evidence lists an instrument more than once")
    for item in instruments:
        if item.symbol == profile_symbol and item.currency_profit != profit:
            raise ConversionEvidenceError(
                f"instrument {item.symbol} reports profit currency {item.currency_profit}, "
                f"contradicting the evidence profit currency {profit}"
            )
    if not isinstance(raw["quotes"], Mapping):
        raise ConversionEvidenceError("conversion evidence quotes must be an object")
    unknown = sorted(set(map(str, raw["quotes"])) - set(symbols))
    if unknown:
        raise ConversionEvidenceError(f"quotes for undeclared instruments {unknown!r}")
    quotes = {symbol: _quotes(symbol, series, low, high)
              for symbol, series in raw["quotes"].items()}
    gaps = None
    if version == 2:
        raw_gaps = raw["session_gap_closes"]
        if not isinstance(raw_gaps, Mapping) or not raw_gaps or not set(raw_gaps) <= set(symbols):
            raise ConversionEvidenceError("session-gap instruments are malformed")
        gaps = {}
        for symbol, entries in raw_gaps.items():
            if not isinstance(entries, list) or not entries:
                raise ConversionEvidenceError("session-gap closes must be nonempty lists")
            instants = tuple(_instant("session-gap close", value) for value in entries)
            if (any(utc_text(item) != text for item, text in zip(instants, entries, strict=True))
                    or any(a >= b for a, b in zip(instants, instants[1:], strict=False))):
                raise ConversionEvidenceError("session-gap closes must be canonical and sorted")
            gaps[symbol] = frozenset(instants)
    return ConversionEvidence(
        sha256=actual,
        profile_sha256=profile_sha256,
        account_currency=_currency("account_currency", raw["account_currency"]),
        profit_currency=profit,
        profile_symbol=profile_symbol,
        window_from=low,
        window_to=high,
        instruments=instruments,
        quotes=quotes,
        session_gap_closes=gaps,
    )


def _leg(instrument: RouteInstrument, source: str, target: str) -> RouteLeg | None:
    """`instrument` as a step paying `source` with `target`, if it links them."""
    if instrument.trade_calc_mode not in FX_ROUTE_CALC_MODES:
        return None
    pair = (instrument.currency_base, instrument.currency_profit)
    if pair == (source, target):
        return RouteLeg(instrument, inverse=False)
    if pair == (target, source):
        return RouteLeg(instrument, inverse=True)
    return None


def resolve_route_from_instruments(
    instruments: Sequence[RouteInstrument],
    *,
    profit_currency: str,
    account_currency: str,
    profile_symbol: str,
    preferred_suffix: str,
) -> ConversionRoute:
    """The deterministic route from profit to account currency, from metadata only.

    One leg before two. Among one-leg routes: the profile's own instrument,
    then the profile suffix, then direct before inverse, then symbol. Among
    crosses: a route through the profile's own instrument, then most legs with
    the profile suffix, then the pivot currency, then the leg symbols. No valid
    route is a refusal, never a guess. Shared by evidence resolution and the
    observed profile capability, so both always pick the same route.
    """
    source, target = profit_currency, account_currency

    def suffix_miss(leg: RouteLeg) -> int:
        return 0 if not preferred_suffix or leg.symbol.endswith(preferred_suffix) else 1

    singles = [leg for item in instruments if (leg := _leg(item, source, target)) is not None]
    if singles:
        best = min(singles, key=lambda leg: (
            leg.symbol != profile_symbol, suffix_miss(leg), leg.inverse, leg.symbol))
        return ConversionRoute((best,))
    crosses: list[tuple[str, RouteLeg, RouteLeg]] = []
    for first in instruments:
        for pivot in (first.currency_base, first.currency_profit):
            if pivot in (source, target):
                continue
            leg1 = _leg(first, source, pivot)
            if leg1 is None:
                continue
            for second in instruments:
                leg2 = _leg(second, pivot, target)
                if leg2 is not None:
                    crosses.append((pivot, leg1, leg2))
    if not crosses:
        raise ConversionEvidenceError(
            f"no supported conversion route from {source} to {target} in the observed "
            "instrument metadata"
        )
    _, leg1, leg2 = min(crosses, key=lambda item: (
        profile_symbol not in (item[1].symbol, item[2].symbol),
        suffix_miss(item[1]) + suffix_miss(item[2]), item[0], item[1].symbol, item[2].symbol))
    return ConversionRoute((leg1, leg2))


def resolve_conversion_route(
    evidence: ConversionEvidence, *, preferred_suffix: str
) -> ConversionRoute:
    """The route for `evidence`, by `resolve_route_from_instruments`."""
    return resolve_route_from_instruments(
        evidence.instruments,
        profit_currency=evidence.profit_currency,
        account_currency=evidence.account_currency,
        profile_symbol=evidence.profile_symbol,
        preferred_suffix=preferred_suffix,
    )


def _instrument_document(instrument: RouteInstrument) -> dict[str, object]:
    return {"symbol": instrument.symbol, "currency_base": instrument.currency_base,
            "currency_profit": instrument.currency_profit,
            "trade_calc_mode": instrument.trade_calc_mode}


def observed_route_capability(
    instruments: Sequence[RouteInstrument],
    *,
    profit_currency: str,
    account_currency: str,
    profile_symbol: str,
    preferred_suffix: str,
) -> list[dict[str, object]] | None:
    """The compact profile capability for an observed catalog, or None if no route.

    Route metadata only (the resolved legs' instrument facts, in route order);
    it proves nothing about historical ticks or close-time coverage.
    """
    try:
        route = resolve_route_from_instruments(
            instruments, profit_currency=profit_currency, account_currency=account_currency,
            profile_symbol=profile_symbol, preferred_suffix=preferred_suffix)
    except ConversionEvidenceError:
        return None
    return [_instrument_document(leg.instrument) for leg in route.legs]


def parse_route_capability(raw: object) -> tuple[RouteInstrument, ...]:
    """Strict structure of a stored capability: one or two distinct instruments."""
    if not isinstance(raw, list | tuple) or not 1 <= len(raw) <= 2:
        raise ConversionEvidenceError("a conversion route lists one or two instruments")
    instruments = tuple(_instrument(item) for item in raw)
    if len({item.symbol for item in instruments}) != len(instruments):
        raise ConversionEvidenceError("a conversion route lists an instrument twice")
    return instruments


def validate_route_capability(
    raw: object,
    *,
    profit_currency: str,
    account_currency: str,
    profile_symbol: str,
    preferred_suffix: str,
) -> None:
    """Refuse a capability that is not exactly the resolver's route for its own legs."""
    instruments = parse_route_capability(raw)
    if profit_currency == account_currency:
        raise ConversionEvidenceError(
            "a same-currency profile carries no conversion route"
        )
    for item in instruments:
        if item.symbol == profile_symbol and item.currency_profit != profit_currency:
            raise ConversionEvidenceError(
                f"route instrument {item.symbol} contradicts the profile profit currency"
            )
    route = resolve_route_from_instruments(
        instruments, profit_currency=profit_currency, account_currency=account_currency,
        profile_symbol=profile_symbol, preferred_suffix=preferred_suffix)
    if tuple(leg.instrument for leg in route.legs) != instruments:
        raise ConversionEvidenceError(
            "the stored conversion route is not the resolved route of its own instruments"
        )


def leg_rate(leg: RouteLeg, quote: FxQuote) -> tuple[float, float]:
    """`(rate, price used)` for one leg: `ask`, or `1 / bid` when inverse."""
    return (1.0 / quote.bid, quote.bid) if leg.inverse else (quote.ask, quote.ask)
