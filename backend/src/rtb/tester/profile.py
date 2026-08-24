"""Immutable Strategy Tester execution assumptions and provenance.

The profile is a value object: its canonical JSON is the persisted identity.
It does not launch MT5 and deliberately carries no process or terminal client.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
from dataclasses import dataclass
from typing import Literal, Self

from rtb.broker_clock import BrokerClock
from rtb.tester.errors import TickDataError

__all__ = [
    "InconclusiveExecutionProfileError",
    "TesterExecutionProfile",
]


class InconclusiveExecutionProfileError(ValueError):
    """The profile cannot authorize evidence for a decisive stage."""


def _require_text(name: str, value: str) -> None:
    if not value or value.strip() != value:
        raise ValueError(f"{name} must be non-empty and have no surrounding whitespace")


def _require_finite(name: str, value: float, *, minimum: float | None = None) -> None:
    if isinstance(value, bool) or not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")


@dataclass(frozen=True, slots=True)
class TesterExecutionProfile:
    """Canonical, versioned assumptions for one campaign's tester runs.

    Model 4 is the only profile eligible for decisive evidence. Other MT5
    models remain representable so exploratory work has honest provenance.
    """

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

    def __post_init__(self) -> None:
        if self.schema_version != 1:
            raise ValueError("schema_version must be 1")
        if self.broker_clock is None:
            _require_text("timezone", self.timezone)  # type: ignore[arg-type]
        elif not isinstance(self.broker_clock, BrokerClock) or self.timezone is not None:
            raise ValueError("profile must declare exactly one of timezone or broker_clock")
        if isinstance(self.model, bool) or self.model not in {0, 1, 2, 4}:
            raise ValueError("model must be one of MT5 models 0, 1, 2, or 4")
        _require_finite("deposit", self.deposit, minimum=0.01)
        if isinstance(self.leverage, bool) or self.leverage <= 0:
            raise ValueError("leverage must be a positive integer")
        if isinstance(self.terminal_build, bool) or self.terminal_build <= 0:
            raise ValueError("terminal_build must be a positive integer")
        if self.account_mode not in {"netting", "hedging"}:
            raise ValueError("account_mode must be 'netting' or 'hedging'")
        for name in (
            "currency",
            "terminal_id",
            "tester_agent",
            "broker",
            "data_server",
            "symbol",
            "dataset_snapshot_json",
        ):
            _require_text(name, getattr(self, name))
        if self.currency != self.currency.upper():
            raise ValueError("currency must be uppercase")
        if self.symbol_suffix and not self.symbol.endswith(self.symbol_suffix):
            raise ValueError("symbol must end with symbol_suffix")
        if isinstance(self.symbol_digits, bool) or self.symbol_digits < 0:
            raise ValueError("symbol_digits must be a non-negative integer")
        for name in ("stops_level_points", "freeze_level_points"):
            value = getattr(self, name)
            if isinstance(value, bool) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        for name in ("point", "contract_size", "volume_min", "volume_max", "volume_step"):
            _require_finite(name, getattr(self, name), minimum=0.000000000001)
        if self.volume_max < self.volume_min:
            raise ValueError("volume_max must be >= volume_min")
        for name in ("spread_points", "commission_per_lot", "slippage_points"):
            _require_finite(name, getattr(self, name), minimum=0.0)
        for name in ("swap_long", "swap_short"):
            _require_finite(name, getattr(self, name))
        if not self.sessions:
            raise ValueError("sessions must contain at least one declared session")
        for session in self.sessions:
            _require_text("sessions entry", session)
        try:
            json.loads(self.dataset_snapshot_json)
        except json.JSONDecodeError as exc:
            raise ValueError("dataset_snapshot_json must be valid JSON") from exc
        expected_hash = hashlib.sha256(self.dataset_snapshot_json.encode("utf-8")).hexdigest()
        if self.dataset_sha256 != expected_hash:
            raise ValueError("dataset_sha256 must match the exact dataset_snapshot_json bytes")

    def canonical_json(self) -> str:
        """Stable JSON identity for persistence and cross-boundary comparison."""
        payload = dataclasses.asdict(self)
        payload.pop("broker_clock" if self.broker_clock is None else "timezone")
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
        # Eligibility is deliberately not "complete": per-run environment and
        # dataset attestations are separate evidence introduced at the MT5
        # boundary. A profile alone must never claim a decisive run happened.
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
            from rtb.tester.tickdata import parse_evaluation_dataset_manifest

            manifest = parse_evaluation_dataset_manifest(self.dataset_snapshot_json)
        except (TypeError, ValueError, TickDataError) as exc:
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
        assert self.broker_clock is not None
        return self.broker_clock
