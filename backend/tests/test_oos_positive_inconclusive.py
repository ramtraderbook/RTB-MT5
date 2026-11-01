from __future__ import annotations

from dataclasses import replace

import pytest

from rtb.campaign.professional_gates import evaluate_oos_promotion
from rtb.oos_metrics import EvidenceVerdict, OOSPromotionPolicy, OOSSignificanceEvidence

METRICS = {
    "net_profit": 100.0,
    "stressed_net_expectancy": 1.0,
    "max_drawdown_pct": 5.0,
    "max_profit_concentration": 0.2,
    "profitable_subperiod_fraction": 0.8,
    "is_degradation": 0.2,
}
SIGNIFICANCE = OOSSignificanceEvidence(100, 55, 1.0, 55.0, 50.0, 45.0, 65.0, True, "crosses")


def test_v4_crosses_is_positive_inconclusive_but_v3_still_fails() -> None:
    old = OOSPromotionPolicy(3, 5, 0.0, 20.0, 0.5, 0.6, 0.5)
    new = replace(old, version=4)
    old_result = evaluate_oos_promotion(
        METRICS, policy=old, search_cost=1, significance=SIGNIFICANCE
    )
    new_result = evaluate_oos_promotion(
        METRICS, policy=new, search_cost=1, significance=SIGNIFICANCE
    )
    assert old_result.verdict == EvidenceVerdict.FAIL
    assert new_result.verdict.value == "POSITIVE_INCONCLUSIVE"


@pytest.mark.parametrize("key,value", [
    ("net_profit", 0), ("stressed_net_expectancy", 0), ("max_drawdown_pct", 21),
    ("max_profit_concentration", 0.6), ("profitable_subperiod_fraction", 0.5),
    ("is_degradation", 0.6),
])
def test_v4_crosses_with_another_failure_is_fail(key: str, value: float) -> None:
    policy = OOSPromotionPolicy(4, 5, 0.0, 20.0, 0.5, 0.6, 0.5)
    result = evaluate_oos_promotion(
        {**METRICS, key: value}, policy=policy, search_cost=1, significance=SIGNIFICANCE
    )
    assert result.verdict == EvidenceVerdict.FAIL


@pytest.mark.parametrize("significance", [
    replace(SIGNIFICANCE, verdict="below"),
    replace(SIGNIFICANCE, verdict=None),
    replace(SIGNIFICANCE, normal_approximation_adequate=False),
])
def test_v4_other_significance_failure_is_fail(significance: OOSSignificanceEvidence) -> None:
    policy = OOSPromotionPolicy(4, 5, 0.0, 20.0, 0.5, 0.6, 0.5)
    result = evaluate_oos_promotion(
        METRICS, policy=policy, search_cost=1, significance=significance
    )
    assert result.verdict == EvidenceVerdict.FAIL
