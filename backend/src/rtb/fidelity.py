"""Closed execution-fidelity policy for the staged research funnel."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ExecutionFidelityPolicy:
    """Declare which tester model may produce evidence at each stage.

    The values are intentionally closed.  Adding another policy is an
    architecture change, not a free-form configuration choice.
    """

    schema_version: int = 1
    name: str = "funnel-v1"
    exploration_model: int = 1
    robustness_model: int = 1
    decisive_model: int = 4
    shortlist_size: int = 2
    calibration_minimum_observations: int = 10
    calibration_minimum_first_choice_pass_rate: float = 0.70

    def __post_init__(self) -> None:
        expected = (1, "funnel-v1", 1, 1, 4, 2, 10, 0.70)
        actual = (
            self.schema_version,
            self.name,
            self.exploration_model,
            self.robustness_model,
            self.decisive_model,
            self.shortlist_size,
            self.calibration_minimum_observations,
            self.calibration_minimum_first_choice_pass_rate,
        )
        if actual != expected:
            raise ValueError(
                "execution_fidelity must be the closed funnel-v1 policy: "
                "Model1 exploration/robustness, Model4 decisive/OOS, shortlist 2, "
                "and calibration review after 10 observations below a 0.70 "
                "first-choice pass rate"
            )

    def canonical_json(self) -> str:
        return json.dumps(
            {
                "calibration": {
                    "minimum_first_choice_pass_rate": (
                        self.calibration_minimum_first_choice_pass_rate
                    ),
                    "minimum_observations": self.calibration_minimum_observations,
                },
                "decisive": {
                    "evidence": "decisive-attested",
                    "model": self.decisive_model,
                    "shortlist_size": self.shortlist_size,
                },
                "exploration": {
                    "evidence": "selection-only",
                    "model": self.exploration_model,
                },
                "final_oos": {
                    "evidence": "decisive-attested",
                    "model": self.decisive_model,
                },
                "name": self.name,
                "robustness": {
                    "evidence": "selection-only",
                    "model": self.robustness_model,
                },
                "schema_version": self.schema_version,
            },
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )

    def canonical_sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class RevalidationOutcome:
    verdict: str
    selected_parameters_json: str | None
    selected_shortlist_position: int | None

    def __post_init__(self) -> None:
        if self.verdict not in {"PASS", "FAIL"}:
            raise ValueError("revalidation verdict must be PASS or FAIL")
        if self.verdict == "PASS":
            if self.selected_shortlist_position not in (1, 2):
                raise ValueError("passing revalidation requires a selected shortlist position")
            if self.selected_parameters_json is None:
                raise ValueError("passing revalidation requires selected parameters")
        elif (
            self.selected_parameters_json is not None
            or self.selected_shortlist_position is not None
        ):
            raise ValueError("failed revalidation cannot select parameters")


def default_execution_fidelity() -> ExecutionFidelityPolicy:
    """Return the sole supported policy for every new production path."""
    return ExecutionFidelityPolicy()


def require_fidelity_shortlist_size(
    shortlist_size: object, execution_fidelity: ExecutionFidelityPolicy | None,
) -> None:
    """Bind a pipeline's promotion width to its declared closed policy."""
    if execution_fidelity is not None and shortlist_size != execution_fidelity.shortlist_size:
        raise ValueError(
            "optimization.promotion_shortlist_k must equal the closed "
            "execution_fidelity shortlist_size"
        )


def canonical_execution_fidelity_document() -> dict[str, object]:
    """Return a fresh wire-safe representation of the sole policy."""
    return json.loads(default_execution_fidelity().canonical_json())


def pipeline_profile_sha256(path: str | Path) -> str:
    """Bind a queued drive to the exact profile bytes admission reviewed."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def parse_execution_fidelity(raw: object) -> ExecutionFidelityPolicy:
    if raw is None:
        raise ValueError("execution_fidelity must not be null; omit it to use funnel-v1")
    if not isinstance(raw, Mapping):
        raise ValueError("execution_fidelity must be a JSON object")
    policy = default_execution_fidelity()
    try:
        supplied = json.dumps(raw, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("execution_fidelity is not canonical JSON data") from exc
    if supplied != policy.canonical_json():
        raise ValueError("execution_fidelity differs from the closed funnel-v1 policy")
    return policy


__all__ = [
    "ExecutionFidelityPolicy",
    "RevalidationOutcome",
    "canonical_execution_fidelity_document",
    "default_execution_fidelity",
    "parse_execution_fidelity",
    "pipeline_profile_sha256",
    "require_fidelity_shortlist_size",
]
