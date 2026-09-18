"""Stdlib-only interpretation of the native driver's terminal JSON document."""

from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class NativeInconclusive:
    """An exact, self-consistent native inconclusive terminal result."""

    detail: str


def classify_native_inconclusive(
    *, state: object, exit_code: object, stdout: object, candidate_id: object, campaign_id: object,
) -> NativeInconclusive | None:
    """Accept only the native exit-four document bound to this exact public subject."""
    if state != "failed" or type(exit_code) is not int or exit_code != 4:
        return None
    if (
        not isinstance(stdout, str)
        or not isinstance(candidate_id, str)
        or not isinstance(campaign_id, str)
    ):
        return None
    try:
        document = json.loads(stdout)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(document, dict):
        return None
    if (
        document.get("kind") != "INCONCLUSIVE"
        or type(document.get("exit_code")) is not int
        or document["exit_code"] != 4
        or document.get("candidate_id") != candidate_id
        or document.get("campaign_id") != campaign_id
    ):
        return None
    failure = document.get("failure")
    if isinstance(failure, str) and failure.strip():
        return NativeInconclusive(failure)
    return None


__all__ = ["NativeInconclusive", "classify_native_inconclusive"]
