"""The shared final-OOS explanation reads only the persisted envelope."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from rtb import oos_outcome_explanation as module
from rtb.oos_outcome_explanation import LABEL_ES, explain_oos_decision


def _envelope(verdict: str, *, net: object = 543.02, failing=None) -> str:
    return json.dumps({
        "envelope_version": 1,
        "raw_backtest_metrics": {"total_net_profit": net, "total_trades": 84},
        "oos_promotion": {
            "verdict": verdict,
            "failing_conditions": failing if failing is not None else [
                "significance_crosses_breakeven"
            ],
            "significance": {
                "trade_count": 84, "win_count": 31,
                "observed_net_hit_rate_percent": 36.904761904761905,
                "breakeven_net_hit_rate_percent": 31.58176418885524,
                "confidence_95_low_percent": 26.585516428856437,
                "confidence_95_high_percent": 47.22400738066737,
                "normal_approximation_adequate": True, "verdict": "crosses",
            },
        },
    })


def test_positive_inconclusive_reason_uses_only_persisted_numbers() -> None:
    explanation = explain_oos_decision(_envelope("POSITIVE_INCONCLUSIVE"))
    assert explanation.positive_inconclusive is True
    assert explanation.trade_count == 84 and explanation.win_count == 31
    assert explanation.trades_needed_estimate == 316
    assert explanation.reason_es == (
        f"{LABEL_ES}: ganó 543.02 en el OOS y cumplió todas las condiciones salvo la "
        "significancia estadística. Acierto 36.90% frente a 31.58% necesario para el "
        "equilibrio; el intervalo del 95% (26.59% a 47.22%) incluye el equilibrio, así que "
        "con 84 operaciones la ventaja todavía no se distingue de la suerte. Operaciones "
        "necesarias: unas 316 (estimación, si la ventaja observada se mantiene). No es una "
        "aprobación ni un rechazo."
    )
    assert explanation.to_dict()["positive_inconclusive"] is True


def test_a_fail_keeps_its_numbers_and_gets_no_inconclusive_reason() -> None:
    explanation = explain_oos_decision(_envelope("FAIL"))
    assert explanation.positive_inconclusive is False
    assert explanation.reason_es is None
    assert explanation.observed_hit_rate_percent == 36.904761904761905


def test_missing_numbers_stay_unavailable_never_zero() -> None:
    explanation = explain_oos_decision(_envelope("POSITIVE_INCONCLUSIVE", net="x"))
    assert explanation.net_profit is None
    assert "ganó no disponible en el OOS" in explanation.reason_es


def test_legacy_and_malformed_payloads_explain_nothing() -> None:
    for payload in (None, "", "{", '{"total_net_profit": 5}', "[]"):
        explanation = explain_oos_decision(payload)
        assert explanation.verdict is None and explanation.reason_es is None


def test_the_module_is_a_stdlib_leaf() -> None:
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    names = {
        (node.module or "").split(".")[0]
        for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    } | {
        alias.name.split(".")[0]
        for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names
    }
    assert "rtb" not in names
