"""Immutable Strategy Tester execution assumptions and provenance."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from dataclasses import dataclass
from typing import Literal, Self

from rtb.broker_clock import BrokerClock
from rtb.evaluation_dataset import EvaluationDatasetError, parse_evaluation_dataset_manifest
from rtb.storage.profile_authority import (
    NATIVE_COST_FACT_FIELDS,
    validate_runtime_profile_values,
)

__all__ = ["InconclusiveExecutionProfileError", "TesterExecutionProfile"]


class InconclusiveExecutionProfileError(ValueError):
    """The profile cannot authorize evidence for a decisive stage."""


def _leg_pairs(item: object) -> object:
    """A route leg mapping as sorted immutable (key, value) pairs; anything else as is."""
    if isinstance(item, dict) and all(isinstance(key, str) for key in item):
        return tuple(sorted(item.items()))
    return item


def _is_leg_pairs(item: object) -> bool:
    return isinstance(item, tuple) and all(
        isinstance(pair, tuple) and len(pair) == 2 and isinstance(pair[0], str) for pair in item
    )


@dataclass(frozen=True, slots=True)
class TesterExecutionProfile:
    """Canonical, versioned assumptions for one campaign's tester runs."""

    schema_version: int
    model: int
    deposit: float
    currency: str
    leverage: int
    terminal_id: str
    terminal_build: int
    tester_agent: str
    broker: str
    data_server: str
    account_mode: Literal["netting", "hedging"]
    symbol: str
    symbol_suffix: str
    symbol_digits: int
    point: float
    contract_size: float
    volume_min: float
    volume_max: float
    volume_step: float
    stops_level_points: int
    freeze_level_points: int
    spread_points: float
    commission_per_lot: float
    swap_long: float
    swap_short: float
    slippage_points: float
    sessions: tuple[str, ...]
    timezone: str | None
    dataset_snapshot_json: str
    dataset_sha256: str
    broker_clock: BrokerClock | None = None
    # Native observation only; omission preserves historical canonical identity.
    commondata_path: str | None = None
    # Native symbol facts (T3a): current observations only, omitted when absent,
    # never defaulted, and not historical conversion or cost calibration.
    trade_calc_mode: int | None = None
    currency_profit: str | None = None
    swap_mode: int | None = None
    swap_rollover3days: int | None = None
    # FX4a: the observed FX1 conversion route (one or two instrument facts) for an
    # unequal profit/account currency; route metadata only, omitted when absent.
    # Held as immutable (key, value) pairs per leg so the profile stays hashable and
    # its validated identity cannot change in place; canonical JSON has the dicts.
    currency_conversion_route: tuple[tuple[tuple[str, object], ...], ...] | None = None
    # Append optional observations to preserve the existing positional constructor.
    currency_margin: str | None = None

    def _identity_values(self) -> dict[str, object]:
        values = dataclasses.asdict(self)
        values.pop("broker_clock" if self.broker_clock is None else "timezone")
        route = self.currency_conversion_route
        if isinstance(route, tuple):
            values["currency_conversion_route"] = [
                dict(leg) if _is_leg_pairs(leg) else leg for leg in route
            ]
        for name in ("commondata_path", *NATIVE_COST_FACT_FIELDS):
            if values[name] is None:
                values.pop(name)
        return values

    def __post_init__(self) -> None:
        route = self.currency_conversion_route
        if isinstance(route, list | tuple):
            object.__setattr__(
                self, "currency_conversion_route",
                tuple(_leg_pairs(item) for item in route),
            )
        validate_runtime_profile_values(self._identity_values())

    def canonical_json(self) -> str:
        """Stable JSON identity for persistence and cross-boundary comparison."""
        payload = self._identity_values()
        return json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )

    def canonical_sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()

    @property
    def decisive_status(self) -> Literal["PROFILE_ELIGIBLE", "INCONCLUSIVE"]:
        return "PROFILE_ELIGIBLE" if self.model == 4 else "INCONCLUSIVE"

    def require_decisive(self) -> None:
        if self.model != 4:
            raise InconclusiveExecutionProfileError(
                "decisive evaluation requires MT5 Model 4 real ticks; "
                f"profile uses Model {self.model}"
            )

    def require_professional_decisive(self) -> None:
        """Require the scoped dataset identity used by new professional runs."""
        self.require_decisive()
        try:
            manifest = parse_evaluation_dataset_manifest(
                self.dataset_snapshot_json, decisive=True
            )
        except (EvaluationDatasetError, TypeError, ValueError) as exc:
            raise InconclusiveExecutionProfileError(
                "professional evaluation requires an evaluation-scoped dataset manifest v2"
            ) from exc
        if (
            manifest.terminal_id != self.terminal_id
            or manifest.terminal_build != self.terminal_build
            or manifest.model != self.model
            or manifest.symbol != self.symbol.casefold()
        ):
            raise InconclusiveExecutionProfileError(
                "evaluation-scoped dataset identity differs from the tester profile"
            )

    @classmethod
    def from_json(cls, value: str) -> Self:
        payload = json.loads(value)
        if not isinstance(payload, dict):
            raise ValueError("tester execution profile JSON must contain an object")
        if isinstance(payload.get("sessions"), list):
            payload["sessions"] = tuple(payload["sessions"])
        if payload.get("broker_clock") is not None:
            payload["broker_clock"] = BrokerClock.from_mapping(payload["broker_clock"])
        payload.setdefault("timezone", None)
        return cls(**payload)

    @property
    def clock(self) -> BrokerClock:
        if self.broker_clock is None:
            return BrokerClock("iana", timezone=self.timezone)
        return self.broker_clock
