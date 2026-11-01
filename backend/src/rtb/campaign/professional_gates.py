"""Pure fail-closed gates for professional trial and OOS evidence."""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass
from typing import Protocol

from rtb.oos_metrics import (
    EvidenceVerdict,
    OOSPromotionFailureCode,
    OOSPromotionPolicy,
    OOSSignificanceEvidence,
    finite_number,
    finite_tree,
    raw_backtest_metrics_json,
)
from rtb.tester.receipt import TesterExecutionReceipt

__all__ = [
    "EvidenceVerdict", "OOSPromotionFailureCode", "OOSPromotionPolicy",
    "OOSPromotionResult", "OOSSignificanceEvidence", "TrialSearchEvidence",
    "evaluate_oos_promotion", "oos_decision_metrics_json", "raw_backtest_metrics_json",
    "validate_trial_search",
]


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
        if not finite_tree(parameters) or not finite_tree(metrics):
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
class OOSPromotionResult:
    verdict: EvidenceVerdict
    reasons: tuple[OOSPromotionFailureCode, ...]
    significance: OOSSignificanceEvidence


def oos_decision_metrics_json(
    raw_metrics_json: str,
    *,
    result: OOSPromotionResult,
    policy: OOSPromotionPolicy,
    search_cost: int | None,
) -> str:
    """Write-once OOS decision envelope; legacy bare metrics remain valid."""
    raw_metrics = json.loads(raw_metrics_json)
    if not isinstance(raw_metrics, dict) or not finite_tree(raw_metrics):
        raise ValueError("raw OOS backtest metrics must be a finite JSON object")
    significance = result.significance
    return json.dumps(
        {
            "envelope_version": 1,
            "raw_backtest_metrics": raw_metrics,
            "oos_promotion": {
                "verdict": result.verdict.value,
                "failing_conditions": [reason.value for reason in result.reasons],
                "search_cost": {"present": search_cost is not None, "value": search_cost},
                "significance": dataclasses.asdict(significance),
                "policy": {
                    "name": policy.NAME,
                    "version": policy.version,
                    "thresholds": policy.thresholds(),
                },
            },
        },
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def evaluate_oos_promotion(
    metrics: dict[str, object],
    *,
    policy: OOSPromotionPolicy,
    search_cost: int | None,
    significance: OOSSignificanceEvidence,
) -> OOSPromotionResult:
    required = {
        "net_profit", "stressed_net_expectancy", "max_drawdown_pct",
        "max_profit_concentration", "profitable_subperiod_fraction", "is_degradation",
    }
    if search_cost is None or search_cost <= 0:
        return OOSPromotionResult(
            EvidenceVerdict.INCONCLUSIVE,
            (OOSPromotionFailureCode.SEARCH_COST_UNAVAILABLE,),
            significance,
        )
    if not required.issubset(metrics) or not all(
        finite_number(metrics[key]) for key in required
    ):
        return OOSPromotionResult(
            EvidenceVerdict.FAIL,
            (OOSPromotionFailureCode.POST_DISPATCH_ANALYTICS_DEFECT,),
            significance,
        )
    significance_failure = (
        OOSPromotionFailureCode.SIGNIFICANCE_CROSSES
        if significance.verdict == "crosses"
        else OOSPromotionFailureCode.SIGNIFICANCE_BELOW
        if significance.verdict == "below"
        else OOSPromotionFailureCode.SIGNIFICANCE_UNMEASURABLE
    )
    checks = (
        (float(metrics["net_profit"]) > 0, OOSPromotionFailureCode.NET_PROFIT),
        (float(metrics["stressed_net_expectancy"]) > policy.minimum_stressed_net_expectancy,
         OOSPromotionFailureCode.STRESSED_EXPECTANCY),
        (float(metrics["max_drawdown_pct"]) <= policy.maximum_drawdown_pct,
         OOSPromotionFailureCode.DRAWDOWN),
        (float(metrics["max_profit_concentration"]) <= policy.maximum_profit_concentration,
         OOSPromotionFailureCode.CONCENTRATION),
        (
            float(metrics["profitable_subperiod_fraction"])
            >= policy.minimum_profitable_subperiod_fraction,
            OOSPromotionFailureCode.SUBPERIOD_STABILITY,
        ),
        (float(metrics["is_degradation"]) <= policy.maximum_is_degradation,
         OOSPromotionFailureCode.IS_DEGRADATION),
        (significance.normal_approximation_adequate is True,
         OOSPromotionFailureCode.NORMAL_APPROXIMATION_INADEQUATE),
        (significance.verdict == "above", significance_failure),
    )
    failures = tuple(reason for passed, reason in checks if not passed)
    if policy.version == 4 and failures == (OOSPromotionFailureCode.SIGNIFICANCE_CROSSES,):
        verdict = EvidenceVerdict.POSITIVE_INCONCLUSIVE
    else:
        verdict = EvidenceVerdict.FAIL if failures else EvidenceVerdict.PASS
    return OOSPromotionResult(verdict, failures, significance)
