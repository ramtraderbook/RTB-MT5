"""Deterministic recommendations for new campaigns, independent of results.

The end bound is exclusive, matching the OOS boundary used by fold generation.
When fewer than three 230-day folds fit, two are recommended if they fit;
shorter ranges are refused rather than silently weakening the minimum.
"""

from rtb.walkforward.config import ProfessionalWalkForwardConfig, WalkForwardConfig, WalkForwardMode
from rtb.walkforward.errors import FoldWindowError
from rtb.walkforward.folds import parse_utc_date

CLASSIC_WF_POLICY_VERSION = "classic-wf-policy-v1"
_MIN_FOLD_DAYS = 230
_TARGETS = {
    "M1": 6, "M5": 6, "M15": 6,
    "M30": 5, "H1": 5,
    "H2": 3, "H3": 3, "H4": 3, "H6": 3, "H8": 3,
    "H12": 3, "D1": 3, "W1": 3, "MN1": 3,
}
_MAX_SHARES = {2: 0.65, 3: 0.60, 4: 0.50, 5: 0.45, 6: 0.40}


def resolve_true_walk_forward_policy(
    timeframe: str, train_start: str, train_end_exclusive: str
) -> ProfessionalWalkForwardConfig | None:
    """Recommend a confined anchored plan, or disable it when history is insufficient."""
    if timeframe not in _TARGETS:
        raise ValueError(f"unknown timeframe: {timeframe!r}")
    try:
        days = (parse_utc_date(train_end_exclusive) - parse_utc_date(train_start)).days
    except FoldWindowError as exc:
        raise ValueError(str(exc)) from exc
    if timeframe not in {"M1", "M5", "M15", "M30", "H1"}:
        return None
    for n_windows in (4, 3, 2):
        train_days = days - n_windows * 182
        if train_days >= 365:
            return ProfessionalWalkForwardConfig(
                mode=WalkForwardMode.ANCHORED, n_windows=n_windows, train_days=train_days,
                validation_days=182, step_days=182, min_trades_per_forward_window=10,
                min_profitable_fold_fraction={4: 0.75, 3: 0.66, 2: 1.0}[n_windows],
                max_fold_profit_share={4: 0.50, 3: 0.60, 2: 0.65}[n_windows],
                funnel_stage=True,
            )
    return None


def resolve_classic_walk_forward(
    timeframe: str, train_start: str, train_end: str
) -> WalkForwardConfig:
    """Recommend a config using only timeframe and exclusive IS date bounds."""
    if timeframe not in _TARGETS:
        raise ValueError(f"unknown timeframe: {timeframe!r}")
    try:
        days = (parse_utc_date(train_end) - parse_utc_date(train_start)).days
    except FoldWindowError as exc:
        raise ValueError(str(exc)) from exc
    folds = min(_TARGETS[timeframe], days // _MIN_FOLD_DAYS)
    if folds < 2:
        raise ValueError("in-sample range is too short for two 230-day folds")
    return WalkForwardConfig(
        n_folds=folds,
        min_fold_days=_MIN_FOLD_DAYS,
        min_trades_per_fold=10,
        min_profitable_fold_fraction=0.66,
        max_fold_profit_share=_MAX_SHARES[folds],
    )
