"""Pure canonical professional campaign evaluation scope."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Protocol

from rtb.storage.campaigns import Campaign
from rtb.walkforward.config import ProfessionalWalkForwardConfig, WalkForwardConfig
from rtb.walkforward.folds import generate_fold_windows
from rtb.walkforward.windows import build_forward_windows


class EvaluationPipelineConfigs(Protocol):
    @property
    def walk_forward(self) -> WalkForwardConfig: ...

    @property
    def true_walk_forward(self) -> ProfessionalWalkForwardConfig | None: ...


def _canonical_utc(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def required_evaluation_windows_for_configs(
    campaign: Campaign,
    *,
    walk_forward: WalkForwardConfig,
    true_walk_forward: ProfessionalWalkForwardConfig,
) -> tuple[tuple[str, str], ...]:
    planned = {
        (_canonical_utc(campaign.train_start_utc), _canonical_utc(campaign.train_end_utc)),
        (
            _canonical_utc(campaign.train_start_utc),
            (date.fromisoformat(campaign.oos_start_utc[:10]) - timedelta(days=1)).isoformat()
            + "T00:00:00Z",
        ),
        (_canonical_utc(campaign.train_start_utc), _canonical_utc(campaign.validation_end_utc)),
        (_canonical_utc(campaign.oos_start_utc), _canonical_utc(campaign.oos_end_utc)),
    }
    for window in generate_fold_windows(
        campaign.train_start_utc, campaign.oos_start_utc, walk_forward
    ):
        planned.add((f"{window.from_date}T00:00:00Z", f"{window.to_date}T00:00:00Z"))
    for window in build_forward_windows(
        campaign.train_start_utc, campaign.oos_start_utc, true_walk_forward
    ):
        planned.update(
            {
                (f"{window.train_from}T00:00:00Z", f"{window.train_to}T00:00:00Z"),
                (
                    f"{window.validation_from}T00:00:00Z",
                    f"{window.validation_to}T00:00:00Z",
                ),
            }
        )
    return tuple(sorted(planned))


def required_evaluation_windows(
    campaign: Campaign, configs: EvaluationPipelineConfigs
) -> tuple[tuple[str, str], ...]:
    professional = configs.true_walk_forward
    if professional is None:
        from rtb.orchestrator.errors import InputBindingError

        raise InputBindingError("profile-bound campaign requires true walk-forward config")
    return required_evaluation_windows_for_configs(
        campaign,
        walk_forward=configs.walk_forward,
        true_walk_forward=professional,
    )


__all__ = ["required_evaluation_windows", "required_evaluation_windows_for_configs"]
