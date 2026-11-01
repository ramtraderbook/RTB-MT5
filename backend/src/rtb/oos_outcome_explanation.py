"""One explanation of a persisted final-OOS decision, shared by every surface.

Reports, the pipeline closure, API projections and the React app all render
the SAME reason for a final-OOS outcome, built here from the write-once
`oos_results.metrics_json` envelope. Nothing is recomputed from deals: every
number is read from the persisted `oos_promotion.significance` block, and a
missing number stays unavailable (None), never zero.

`trades_needed_estimate` is the one derived figure: the trades that the SAME
observed edge would need for its 95% interval to clear breakeven,
ceil(z^2 * p * (1 - p) / (p - breakeven)^2). It is labelled an estimate,
assumes the edge holds and trades are independent, and is never a verdict.

A root-level leaf: stdlib only, no `rtb` import, so `rtb.api`,
`rtb.reporting` and `rtb.storage` can all use it.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass

Z_95 = 1.959963984540054

POSITIVE_INCONCLUSIVE = "POSITIVE_INCONCLUSIVE"
LABEL_ES = "Positivo no concluyente"

__all__ = [
    "LABEL_ES",
    "POSITIVE_INCONCLUSIVE",
    "OOSOutcomeExplanation",
    "explain_oos_decision",
]


@dataclass(frozen=True, slots=True)
class OOSOutcomeExplanation:
    verdict: str | None
    failing_conditions: tuple[str, ...]
    net_profit: float | None
    trade_count: int | None
    win_count: int | None
    observed_hit_rate_percent: float | None
    breakeven_hit_rate_percent: float | None
    confidence_low_percent: float | None
    confidence_high_percent: float | None
    trades_needed_estimate: int | None
    reason_es: str | None

    @property
    def positive_inconclusive(self) -> bool:
        return self.verdict == POSITIVE_INCONCLUSIVE

    def to_dict(self) -> dict[str, object]:
        data = {field: getattr(self, field) for field in self.__dataclass_fields__}
        data["failing_conditions"] = list(self.failing_conditions)
        data["positive_inconclusive"] = self.positive_inconclusive
        return data


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _integer(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _pct(value: float | None) -> str:
    return "no disponible" if value is None else f"{value:.2f}%"


def _trades_needed(p_percent: float | None, breakeven_percent: float | None) -> int | None:
    if p_percent is None or breakeven_percent is None:
        return None
    p, breakeven = p_percent / 100.0, breakeven_percent / 100.0
    margin = p - breakeven
    if margin <= 0 or not 0 < p < 1:
        return None
    return math.ceil(Z_95**2 * p * (1.0 - p) / margin**2 - 1e-9)


def explain_oos_decision(metrics_json: str | None) -> OOSOutcomeExplanation:
    """Explain a persisted final-OOS envelope; legacy/raw payloads explain nothing."""
    empty = OOSOutcomeExplanation(None, (), None, None, None, None, None, None, None, None, None)
    try:
        envelope = json.loads(metrics_json) if metrics_json else None
    except (TypeError, ValueError):
        return empty
    if not isinstance(envelope, dict) or not isinstance(envelope.get("oos_promotion"), dict):
        return empty
    promotion = envelope["oos_promotion"]
    significance = promotion.get("significance")
    significance = significance if isinstance(significance, dict) else {}
    raw = envelope.get("raw_backtest_metrics")
    raw = raw if isinstance(raw, dict) else {}
    verdict = promotion.get("verdict") if isinstance(promotion.get("verdict"), str) else None
    failing = tuple(
        code for code in promotion.get("failing_conditions", ()) if isinstance(code, str)
    ) if isinstance(promotion.get("failing_conditions"), list) else ()
    net = _number(raw.get("total_net_profit"))
    trades = _integer(significance.get("trade_count"))
    wins = _integer(significance.get("win_count"))
    observed = _number(significance.get("observed_net_hit_rate_percent"))
    breakeven = _number(significance.get("breakeven_net_hit_rate_percent"))
    low = _number(significance.get("confidence_95_low_percent"))
    high = _number(significance.get("confidence_95_high_percent"))
    needed = _trades_needed(observed, breakeven)
    reason = None
    if verdict == POSITIVE_INCONCLUSIVE:
        net_text = "no disponible" if net is None else f"{net:.2f}"
        trades_text = "no disponible" if trades is None else str(trades)
        needed_text = (
            "no disponible" if needed is None
            else f"unas {needed} (estimación, si la ventaja observada se mantiene)"
        )
        reason = (
            f"{LABEL_ES}: ganó {net_text} en el OOS y cumplió todas las condiciones salvo la "
            f"significancia estadística. Acierto {_pct(observed)} frente a {_pct(breakeven)} "
            f"necesario para el equilibrio; el intervalo del 95% ({_pct(low)} a {_pct(high)}) "
            f"incluye el equilibrio, así que con {trades_text} operaciones la ventaja todavía "
            f"no se distingue de la suerte. Operaciones necesarias: {needed_text}. "
            "No es una aprobación ni un rechazo."
        )
    return OOSOutcomeExplanation(
        verdict, failing, net, trades, wins, observed, breakeven, low, high, needed, reason
    )
