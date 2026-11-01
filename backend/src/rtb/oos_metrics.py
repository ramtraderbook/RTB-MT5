"""Strict parsing for legacy and v1-enveloped OOS backtest metrics."""

from __future__ import annotations

import dataclasses
import json
import math
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar


class EvidenceVerdict(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"
    POSITIVE_INCONCLUSIVE = "POSITIVE_INCONCLUSIVE"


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


class _OOSSignificanceVerdict(StrEnum):
    ABOVE = "above"
    BELOW = "below"
    CROSSES = "crosses"


@dataclass(frozen=True, slots=True)
class OOSSignificanceEvidence:
    """Immutable reporting-derived values consumed by the OOS campaign gate."""

    trade_count: int
    win_count: int | None
    payoff_ratio: float | None
    observed_net_hit_rate_percent: float | None
    breakeven_net_hit_rate_percent: float | None
    confidence_95_low_percent: float | None
    confidence_95_high_percent: float | None
    normal_approximation_adequate: bool | None
    verdict: str | None


@dataclass(frozen=True, slots=True)
class OOSPromotionPolicy:
    NAME: ClassVar[str] = "professional-oos-promotion"

    version: int
    minimum_normal_approximation_count: int
    minimum_stressed_net_expectancy: float
    maximum_drawdown_pct: float
    maximum_profit_concentration: float
    minimum_profitable_subperiod_fraction: float
    maximum_is_degradation: float

    def __post_init__(self) -> None:
        if type(self.version) is not int or self.version not in (3, 4):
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
    def current_professional(cls) -> OOSPromotionPolicy:
        """The policy a NEW campaign pins for the `professional` profile.

        Version 4 keeps every version-3 threshold and adds one outcome: when the
        sole failing condition is `significance_crosses_breakeven` the verdict is
        `POSITIVE_INCONCLUSIVE` instead of `FAIL`. Existing pins keep their exact
        bytes; a v3 campaign is always evaluated with its own v3 pin.
        """
        return cls(4, 5, 0.0, 20.0, 0.5, 0.6, 0.5)

    @classmethod
    def conservative_defaults(cls) -> OOSPromotionPolicy:
        return cls.calibrated_defaults()

    def canonical_json(self) -> str:
        return json.dumps(dataclasses.asdict(self), sort_keys=True, separators=(",", ":"))

    def thresholds(self) -> dict[str, int | float]:
        return {
            field.name: getattr(self, field.name)
            for field in dataclasses.fields(self)
            if field.name != "version"
        }


_EXPLICIT_NONE_OOS_PROMOTION_POLICY_JSON = '{"name":"none","version":1}'


def canonical_oos_promotion_policy(policy: OOSPromotionPolicy | None) -> str:
    """Return the exact versioned identity for a configured promotion selection."""
    return _EXPLICIT_NONE_OOS_PROMOTION_POLICY_JSON if policy is None else policy.canonical_json()


def parse_canonical_oos_promotion_policy(policy_json: str) -> OOSPromotionPolicy | None:
    """Parse only a supported, byte-canonical persisted policy selection."""
    try:
        payload = json.loads(policy_json)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("OOS promotion policy is not valid JSON") from exc
    if policy_json == _EXPLICIT_NONE_OOS_PROMOTION_POLICY_JSON:
        return None
    if not isinstance(payload, dict):
        raise ValueError("OOS promotion policy must be an object")
    fields = {field.name for field in dataclasses.fields(OOSPromotionPolicy)}
    if set(payload) != fields:
        raise ValueError("OOS promotion policy is unsupported")
    try:
        policy = OOSPromotionPolicy(**payload)
    except (TypeError, ValueError) as exc:
        raise ValueError("OOS promotion policy is unsupported") from exc
    if policy.canonical_json() != policy_json:
        raise ValueError("OOS promotion policy is not canonical")
    return policy


_EVIDENCE_VERDICTS = frozenset(member.value for member in EvidenceVerdict)
_OOS_PROMOTION_FAILURE_CODES = frozenset(member.value for member in OOSPromotionFailureCode)
_SIGNIFICANCE_KEYS = frozenset(field.name for field in dataclasses.fields(OOSSignificanceEvidence))
_SIGNIFICANCE_VERDICTS = frozenset(member.value for member in _OOSSignificanceVerdict)
_POLICY_THRESHOLDS = frozenset(
    field.name for field in dataclasses.fields(OOSPromotionPolicy) if field.name != "version"
)


def finite_tree(value: object) -> bool:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return True
    if isinstance(value, (int, float)):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(finite_tree(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and finite_tree(item) for key, item in value.items())
    return False


def _is_int(value: object) -> bool:
    return type(value) is int


def finite_number(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _validate_oos_decision_envelope(envelope: dict[str, object]) -> dict[str, object]:
    """Validate the complete v1 decision record before exposing its raw metrics."""
    if set(envelope) != {"envelope_version", "raw_backtest_metrics", "oos_promotion"}:
        raise ValueError("OOS metrics envelope has unknown or missing keys")
    if envelope["envelope_version"] != 1 or not _is_int(envelope["envelope_version"]):
        raise ValueError("OOS metrics envelope version is unsupported")
    raw = envelope["raw_backtest_metrics"]
    promotion = envelope["oos_promotion"]
    if not isinstance(raw, dict) or not finite_tree(raw) or not isinstance(promotion, dict):
        raise ValueError("OOS metrics envelope has malformed raw metrics or promotion")
    if set(promotion) != {"verdict", "failing_conditions", "search_cost", "significance", "policy"}:
        raise ValueError("OOS metrics envelope promotion has unknown or missing keys")
    if promotion["verdict"] not in _EVIDENCE_VERDICTS:
        raise ValueError("OOS metrics envelope verdict is malformed")
    failing = promotion["failing_conditions"]
    if not isinstance(failing, list) or any(
        not isinstance(item, str) or item not in _OOS_PROMOTION_FAILURE_CODES for item in failing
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
    if not isinstance(significance, dict) or set(significance) != _SIGNIFICANCE_KEYS:
        raise ValueError("OOS metrics envelope significance has unknown or missing keys")
    nullable_numbers = {
        "payoff_ratio", "observed_net_hit_rate_percent", "breakeven_net_hit_rate_percent",
        "confidence_95_low_percent", "confidence_95_high_percent",
    }
    if (
        not _is_int(significance["trade_count"])
        or significance["trade_count"] < 0
        or (significance["win_count"] is not None and not _is_int(significance["win_count"]))
        or any(significance[key] is not None and not finite_number(significance[key])
               for key in nullable_numbers)
        or significance["normal_approximation_adequate"] is not None
        and type(significance["normal_approximation_adequate"]) is not bool
        or significance["verdict"] is not None
        and significance["verdict"] not in _SIGNIFICANCE_VERDICTS
    ):
        raise ValueError("OOS metrics envelope significance is malformed")
    policy = promotion["policy"]
    if (
        not isinstance(policy, dict)
        or set(policy) != {"name", "version", "thresholds"}
        or policy["name"] != OOSPromotionPolicy.NAME
        or policy["version"] not in (3, 4)
        or not _is_int(policy["version"])
        or not isinstance(policy["thresholds"], dict)
        or set(policy["thresholds"]) != _POLICY_THRESHOLDS
        or not all(finite_number(policy["thresholds"][key]) for key in _POLICY_THRESHOLDS)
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
    if not finite_tree(raw):
        raise ValueError("OOS metrics contain a non-finite value")
    return json.dumps(raw, sort_keys=True, separators=(",", ":"), allow_nan=False)
