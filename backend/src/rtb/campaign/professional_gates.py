"""Pure fail-closed gates for professional trial and OOS evidence."""

from __future__ import annotations

import dataclasses
import json
import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from rtb.tester.receipt import TesterExecutionReceipt

__all__ = [
    "EvidenceVerdict", "OOSPromotionFailureCode", "OOSPromotionPolicy",
    "OOSPromotionResult", "OOSSignificanceEvidence", "TrialSearchEvidence",
    "evaluate_oos_promotion", "oos_decision_metrics_json", "raw_backtest_metrics_json",
    "validate_trial_search",
]


class EvidenceVerdict(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


class OOSPromotionFailureCode(StrEnum):
    NET_PROFIT = "net_profit_not_positive"
    STRESSED_EXPECTANCY = "stressed_expectancy_below_minimum"
    DRAWDOWN = "drawdown_exceeds_maximum"
    CONCENTRATION = "profit_concentration_exceeds_maximum"
    SUBPERIOD_STABILITY = "profitable_subperiod_fraction_below_minimum"
    IS_DEGRADATION = "in_sample_degradation_exceeds_maximum"
    NORMAL_APPROXIMATION_INADEQUATE = "normal_approximation_inadequate"
    SEARCH_COST_UNAVAILABLE = "search_cost_unavailable"
    SIGNIFICANCE_UNMEASURABLE = "significance_unmeasurable"
    SIGNIFICANCE_CROSSES = "significance_crosses_breakeven"
    SIGNIFICANCE_BELOW = "significance_below_breakeven"
    POST_DISPATCH_ANALYTICS_DEFECT = "post_dispatch_analytics_defect"


@dataclass(frozen=True, slots=True)
class OOSSignificanceEvidence:
    """Immutable reporting-derived values consumed by this pure campaign gate."""

    trade_count: int
    win_count: int | None
    payoff_ratio: float | None
    observed_net_hit_rate_percent: float | None
    breakeven_net_hit_rate_percent: float | None
    confidence_95_low_percent: float | None
    confidence_95_high_percent: float | None
    normal_approximation_adequate: bool | None
    verdict: str | None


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
    minimum_normal_approximation_count: int
    minimum_stressed_net_expectancy: float
    maximum_drawdown_pct: float
    maximum_profit_concentration: float
    minimum_profitable_subperiod_fraction: float
    maximum_is_degradation: float

    def __post_init__(self) -> None:
        if self.version != 3:
            raise ValueError("unsupported professional OOS promotion policy version")

    @classmethod
    def calibrated_defaults(cls) -> OOSPromotionPolicy:
        """The measured System-A OOS policy.

        Deflated Sharpe/search cost is deliberately absent from gate thresholds:
        its historical input crosses campaigns, so it cannot be part of a stable
        per-candidate verdict. Search cost is presence evidence only.
        """
        return cls(3, 5, 0.0, 20.0, 0.5, 0.6, 0.5)

    @classmethod
    def conservative_defaults(cls) -> OOSPromotionPolicy:
        return cls.calibrated_defaults()

    def canonical_json(self) -> str:
        return json.dumps(dataclasses.asdict(self), sort_keys=True, separators=(",", ":"))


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
    if not isinstance(raw_metrics, dict) or not _finite_tree(raw_metrics):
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
                    "name": "professional-oos-promotion",
                    "version": policy.version,
                    "thresholds": {
                        field: getattr(policy, field)
                        for field in (
                            "minimum_normal_approximation_count",
                            "minimum_stressed_net_expectancy",
                            "maximum_drawdown_pct",
                            "maximum_profit_concentration",
                            "minimum_profitable_subperiod_fraction",
                            "maximum_is_degradation",
                        )
                    },
                },
            },
        },
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _is_int(value: object) -> bool:
    return type(value) is int


def _is_finite_number(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _validate_oos_decision_envelope(envelope: dict[str, object]) -> dict[str, object]:
    """Validate the complete v1 decision record before exposing its raw metrics."""
    if set(envelope) != {"envelope_version", "raw_backtest_metrics", "oos_promotion"}:
        raise ValueError("OOS metrics envelope has unknown or missing keys")
    if envelope["envelope_version"] != 1 or not _is_int(envelope["envelope_version"]):
        raise ValueError("OOS metrics envelope version is unsupported")
    raw = envelope["raw_backtest_metrics"]
    promotion = envelope["oos_promotion"]
    if not isinstance(raw, dict) or not _finite_tree(raw) or not isinstance(promotion, dict):
        raise ValueError("OOS metrics envelope has malformed raw metrics or promotion")
    if set(promotion) != {"verdict", "failing_conditions", "search_cost", "significance", "policy"}:
        raise ValueError("OOS metrics envelope promotion has unknown or missing keys")
    if promotion["verdict"] not in {member.value for member in EvidenceVerdict}:
        raise ValueError("OOS metrics envelope verdict is malformed")
    failing = promotion["failing_conditions"]
    failure_codes = {member.value for member in OOSPromotionFailureCode}
    if not isinstance(failing, list) or any(
        not isinstance(item, str) or item not in failure_codes for item in failing
    ):
        raise ValueError("OOS metrics envelope failing conditions are malformed")
    search_cost = promotion["search_cost"]
    if not isinstance(search_cost, dict) or set(search_cost) != {"present", "value"}:
        raise ValueError("OOS metrics envelope search cost is malformed")
    if type(search_cost["present"]) is not bool or (
        search_cost["value"] is not None and not _is_int(search_cost["value"])
    ) or search_cost["present"] is not (search_cost["value"] is not None):
        raise ValueError("OOS metrics envelope search cost is malformed")
    significance = promotion["significance"]
    significance_keys = {field.name for field in dataclasses.fields(OOSSignificanceEvidence)}
    if not isinstance(significance, dict) or set(significance) != significance_keys:
        raise ValueError("OOS metrics envelope significance has unknown or missing keys")
    nullable_numbers = {
        "payoff_ratio", "observed_net_hit_rate_percent", "breakeven_net_hit_rate_percent",
        "confidence_95_low_percent", "confidence_95_high_percent",
    }
    if (
        not _is_int(significance["trade_count"])
        or significance["trade_count"] < 0
        or (significance["win_count"] is not None and not _is_int(significance["win_count"]))
        or any(significance[key] is not None and not _is_finite_number(significance[key])
               for key in nullable_numbers)
        or significance["normal_approximation_adequate"] is not None
        and type(significance["normal_approximation_adequate"]) is not bool
        or significance["verdict"] is not None
        and significance["verdict"] not in {"above", "below", "crosses"}
    ):
        raise ValueError("OOS metrics envelope significance is malformed")
    policy = promotion["policy"]
    thresholds = (
        "minimum_normal_approximation_count", "minimum_stressed_net_expectancy",
        "maximum_drawdown_pct", "maximum_profit_concentration",
        "minimum_profitable_subperiod_fraction", "maximum_is_degradation",
    )
    if (
        not isinstance(policy, dict)
        or set(policy) != {"name", "version", "thresholds"}
        or policy["name"] != "professional-oos-promotion"
        or policy["version"] != 3
        or not _is_int(policy["version"])
        or not isinstance(policy["thresholds"], dict)
        or set(policy["thresholds"]) != set(thresholds)
        or not all(_is_finite_number(policy["thresholds"][key]) for key in thresholds)
        or not _is_int(policy["thresholds"]["minimum_normal_approximation_count"])
    ):
        raise ValueError("OOS metrics envelope policy is malformed or unsupported")
    return raw


def raw_backtest_metrics_json(metrics_json: str) -> str:
    """Return validated canonical raw metrics from bare legacy or envelope v1 JSON."""
    try:
        parsed = json.loads(metrics_json)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("OOS metrics are not valid JSON") from exc
    if not isinstance(parsed, dict):
        raise ValueError("OOS metrics must be a JSON object")
    reserved_envelope_keys = {"raw_backtest_metrics", "oos_promotion"}
    if "envelope_version" not in parsed:
        if reserved_envelope_keys & set(parsed):
            raise ValueError("OOS metrics envelope is missing its version")
        raw = parsed
    else:
        raw = _validate_oos_decision_envelope(parsed)
    if not _finite_tree(raw):
        raise ValueError("OOS metrics contain a non-finite value")
    return json.dumps(raw, sort_keys=True, separators=(",", ":"), allow_nan=False)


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
        _is_finite_number(metrics[key]) for key in required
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
    return OOSPromotionResult(
        EvidenceVerdict.FAIL if failures else EvidenceVerdict.PASS,
        failures,
        significance,
    )
