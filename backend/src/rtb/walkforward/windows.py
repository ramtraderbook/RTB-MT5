"""Pure canonical true walk-forward window construction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from rtb.walkforward.config import ProfessionalWalkForwardConfig, WalkForwardMode
from rtb.walkforward.errors import FoldWindowError
from rtb.walkforward.folds import parse_utc_date


@dataclass(frozen=True, slots=True)
class ForwardWindow:
    index: int
    train_from: str
    train_to: str
    validation_from: str
    validation_to: str


def build_forward_windows(
    train_start_utc: str,
    oos_start_utc: str,
    config: ProfessionalWalkForwardConfig,
) -> tuple[ForwardWindow, ...]:
    start = parse_utc_date(train_start_utc)
    oos_start = parse_utc_date(oos_start_utc)
    windows: list[ForwardWindow] = []
    for index in range(config.n_windows):
        train_from = (
            start
            if config.mode is WalkForwardMode.ANCHORED
            else start + timedelta(days=index * config.step_days)
        )
        train_to = start + timedelta(days=config.train_days - 1 + index * config.step_days)
        validation_from = train_to + timedelta(days=1)
        validation_to = validation_from + timedelta(days=config.validation_days - 1)
        if validation_to >= oos_start:
            raise FoldWindowError(
                f"forward window {index} reaches locked OOS boundary {oos_start.isoformat()}"
            )
        windows.append(
            ForwardWindow(
                index,
                train_from.isoformat(),
                train_to.isoformat(),
                validation_from.isoformat(),
                validation_to.isoformat(),
            )
        )
    return tuple(windows)


__all__ = ["ForwardWindow", "build_forward_windows"]
