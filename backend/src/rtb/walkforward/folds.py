"""Pure fold-window generator (change `campaign-walk-forward`, PR1,
task 3.1).

`generate_fold_windows()` is a pure function of `(train_start_utc,
oos_start_utc, config)` -- no clock, no random reads (spec
`walk-forward-robustness`, requirement "Deterministic Orchestration
Over Independently Deterministic Per-Fold Backtests"). Same inputs
called twice always produce identical fold windows.

**Pinned arithmetic** (design decision 1, "Folding scheme" -- ROLLING,
N equal-length, contiguous, non-overlapping windows flush against the
OOS boundary, remainder dropped at the FRONT/oldest):

    D = (oos_date - train_start_date).days
    L = D // n_folds                    -- raise FoldWindowError if L < min_fold_days
    r = D % n_folds
    fold i = inclusive dates [train_start_date + r + i*L,
                               train_start_date + r + (i+1)*L - 1]

Post-conditions (tested in `test_walkforward_folds.py`): folds are
disjoint and contiguous; `fold[0].from_date >= train_start_date`;
`fold[-1].to_date < oos_date` (the last fold ends the day BEFORE OOS,
never touching it) -- spec `walk-forward-robustness`, requirement
"In-Sample Fold Confinement Is Load-Bearing".
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.errors import FoldWindowError
from rtb.walkforward.models import FoldWindow

__all__ = ["generate_fold_windows", "parse_utc_date"]


def parse_utc_date(text: str) -> date:
    """Parse a contractually-UTC TEXT timestamp (`YYYY-MM-DD` bare
    calendar date, or a full ISO-8601 datetime that is either
    `Z`-suffixed or carries an explicit `+00:00`/`-00:00` offset) down
    to its calendar `date`.

    FAILS CLOSED with `FoldWindowError` on any non-UTC offset (e.g.
    `+05:00`) instead of silently taking that offset's LOCAL calendar
    date -- the campaign columns this parses (`train_start_utc`,
    `oos_start_utc`) are contractually UTC TEXT, and a non-UTC/naive
    offset here could shift fold confinement enough to let a fold cross
    the true UTC OOS instant (spec `walk-forward-robustness`,
    requirement "In-Sample Fold Confinement Is Load-Bearing"). A bare
    `YYYY-MM-DD` date (no time/offset at all) is still accepted as UTC,
    for the sanctioned date-only fixtures."""
    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise FoldWindowError(
            f"{text!r} is not a valid ISO-8601 date or UTC timestamp: {exc}"
        ) from exc
    if parsed.tzinfo is not None and parsed.utcoffset() != timedelta(0):
        raise FoldWindowError(
            f"{text!r} has a non-UTC offset ({parsed.utcoffset()}); campaign "
            "timestamps are contractually UTC -- refusing to silently take a "
            "local calendar date that could shift fold confinement across the "
            "true UTC oos_start_utc instant"
        )
    return parsed.date()


def generate_fold_windows(
    train_start_utc: str, oos_start_utc: str, config: WalkForwardConfig
) -> tuple[FoldWindow, ...]:
    """Generate `config.n_folds` rolling, non-overlapping fold windows
    strictly confined to `train_start_utc .. oos_start_utc`, per the
    pinned arithmetic in this module's docstring.

    Raises `FoldWindowError` -- BEFORE any fold window is produced or
    dispatched -- if `oos_start_utc` is not strictly after
    `train_start_utc`, or if the computed fold length `L` would fall
    below `config.min_fold_days` (spec `walk-forward-robustness`,
    scenario "A fold crossing oos_start_utc is rejected")."""
    train_start_date = parse_utc_date(train_start_utc)
    oos_date = parse_utc_date(oos_start_utc)

    total_days = (oos_date - train_start_date).days
    if total_days <= 0:
        raise FoldWindowError(
            f"oos_start_utc ({oos_start_utc!r}) must be strictly after "
            f"train_start_utc ({train_start_utc!r}); got a {total_days}-day "
            "in-sample range"
        )

    fold_length_days = total_days // config.n_folds
    if fold_length_days < config.min_fold_days:
        raise FoldWindowError(
            f"computed fold length ({fold_length_days} day(s), from a "
            f"{total_days}-day in-sample range split into {config.n_folds} "
            f"fold(s)) is below WalkForwardConfig.min_fold_days "
            f"({config.min_fold_days!r}); no fold windows produced or dispatched"
        )

    remainder_days = total_days % config.n_folds

    windows: list[FoldWindow] = []
    for index in range(config.n_folds):
        fold_start = train_start_date + timedelta(
            days=remainder_days + index * fold_length_days
        )
        fold_end = train_start_date + timedelta(
            days=remainder_days + (index + 1) * fold_length_days - 1
        )
        windows.append(
            FoldWindow(
                index=index,
                from_date=fold_start.isoformat(),
                to_date=fold_end.isoformat(),
            )
        )
    return tuple(windows)
