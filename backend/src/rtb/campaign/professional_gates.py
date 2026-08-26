"""Pure fail-closed gates for professional trial and OOS evidence."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from rtb.tester.receipt import TesterExecutionReceipt

__all__ = [
    "EvidenceVerdict", "OOSPromotionPolicy", "OOSPromotionResult",
    "TrialSearchEvidence", "evaluate_oos_promotion", "validate_trial_search",
]


class EvidenceVerdict(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


class TrialLike(Protocol):
    ordinal: int
    parameters_json: str
    metrics_json: str
    tester_receipt_json: str
    tester_receipt_sha256: str


@dataclass(frozen=True, slots=True)
class TrialSearchEvidence:
    total_search_cost: int
    selected_ordinal: int | None


def _finite_tree(value: object) -> bool:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return True
    if isinstance(value, (int, float)):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(_finite_tree(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and _finite_tree(item) for key, item in value.items())
    return False


def validate_trial_search(
    trials: tuple[TrialLike, ...], *, dispatched_count: int
) -> TrialSearchEvidence:
    if dispatched_count <= 0 or len(trials) != dispatched_count:
        raise ValueError("trial evidence is incomplete for the dispatched search")
    ordinals = [trial.ordinal for trial in trials]
    if sorted(ordinals) != list(range(1, dispatched_count + 1)):
        raise ValueError("trial ordinals are duplicate or non-contiguous")
    selected: list[int] = []
    for trial in trials:
        try:
            parameters = json.loads(trial.parameters_json)
            metrics = json.loads(trial.metrics_json)
            receipt = TesterExecutionReceipt.from_json(trial.tester_receipt_json)
        except (TypeError, ValueError, json.JSONDecodeError, KeyError) as exc:
            raise ValueError("trial evidence is malformed") from exc
        if not isinstance(parameters, dict) or not isinstance(metrics, dict):
            raise ValueError("trial parameters and metrics must be JSON objects")
        if not _finite_tree(parameters) or not _finite_tree(metrics):
            raise ValueError("trial evidence contains a non-finite value")
        if receipt.canonical_sha256() != trial.tester_receipt_sha256:
            raise ValueError("trial tester receipt digest mismatch")
        receipt.require_decisive()
        if getattr(trial, "verdict", None) == "SELECTED":
            selected.append(trial.ordinal)
    if len(selected) > 1:
        raise ValueError("trial evidence contains duplicate selected points")
    return TrialSearchEvidence(dispatched_count, selected[0] if selected else None)


@dataclass(frozen=True, slots=True)
class OOSPromotionPolicy:
    version: int
    minimum_trades: int
    minimum_stressed_net_expectancy: float
    maximum_drawdown_pct: float
    maximum_profit_concentration: float
    minimum_profitable_subperiod_fraction: float
    maximum_is_degradation: float

    @classmethod
    def calibrated_defaults(cls) -> OOSPromotionPolicy:
        """The measured System-A OOS policy.

        Deflated Sharpe is deliberately absent. Its historical input is a
        cross-campaign family count, so it cannot be part of a stable
        per-candidate verdict.
        """
        return cls(2, 30, 0.0, 20.0, 0.5, 0.6, 0.5)

    @classmethod
    def conservative_defaults(cls) -> OOSPromotionPolicy:
        """Backward-compatible spelling for the calibrated policy."""
        return cls.calibrated_defaults()

    def canonical_json(self) -> str:
        import dataclasses
        return json.dumps(dataclasses.asdict(self), sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class OOSPromotionResult:
    verdict: EvidenceVerdict
    reasons: tuple[str, ...]


def evaluate_oos_promotion(
    metrics: dict[str, object], *, policy: OOSPromotionPolicy, search_cost: int | None
) -> OOSPromotionResult:
    required = {
        "trades", "net_profit", "stressed_net_expectancy", "max_drawdown_pct",
        "max_profit_concentration", "profitable_subperiod_fraction", "is_degradation",
    }
    if search_cost is None or search_cost <= 0 or not required.issubset(metrics):
        return OOSPromotionResult(
            EvidenceVerdict.INCONCLUSIVE, ("statistical evidence incomplete",)
        )
    if not _finite_tree({key: metrics[key] for key in required}):
        return OOSPromotionResult(EvidenceVerdict.INCONCLUSIVE, ("statistical metric non-finite",))
    checks = (
        (float(metrics["trades"]) >= policy.minimum_trades, "minimum trades"),
        (float(metrics["net_profit"]) > 0, "net profit"),
        (
            float(metrics["stressed_net_expectancy"])
            > policy.minimum_stressed_net_expectancy,
            "stressed expectancy",
        ),
        (float(metrics["max_drawdown_pct"]) <= policy.maximum_drawdown_pct, "drawdown"),
        (
            float(metrics["max_profit_concentration"])
            <= policy.maximum_profit_concentration,
            "profit concentration",
        ),
        (
            float(metrics["profitable_subperiod_fraction"])
            >= policy.minimum_profitable_subperiod_fraction,
            "subperiod stability",
        ),
        (
            float(metrics["is_degradation"]) <= policy.maximum_is_degradation,
            "in-sample degradation",
        ),
    )
    failures = tuple(reason for passed, reason in checks if not passed)
    return OOSPromotionResult(EvidenceVerdict.FAIL if failures else EvidenceVerdict.PASS, failures)
