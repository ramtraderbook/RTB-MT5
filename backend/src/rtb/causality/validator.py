"""Pure causal preflight checks; no tester process or database access."""

from __future__ import annotations

from datetime import datetime, timedelta

from rtb.causality.models import (
    CausalityIssue,
    CausalityResult,
    CausalityVerdict,
    StrategyCausalityMetadata,
)

_TIMEFRAME_SECONDS = {
    "M1": 60,
    "M5": 300,
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H4": 14400,
    "D1": 86400,
}


def _utc(text: str) -> datetime:
    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    value = datetime.fromisoformat(normalized)
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError(f"timestamp {text!r} is not explicitly UTC")
    return value


def validate_causality(metadata: StrategyCausalityMetadata) -> CausalityResult:
    issues: list[CausalityIssue] = []
    if not metadata.observations:
        issues.append(
            CausalityIssue(
                "OBSERVATIONS_MISSING",
                "evidence",
                None,
                "at least one causal observation is required",
                False,
            )
        )
    if metadata.required_warmup_bars is None or metadata.available_warmup_bars is None:
        issues.append(
            CausalityIssue(
                "WARMUP_METADATA_MISSING",
                "strategy",
                None,
                "required and available warm-up bars must both be declared",
                False,
            )
        )
    elif (
        isinstance(metadata.required_warmup_bars, bool)
        or isinstance(metadata.available_warmup_bars, bool)
        or not isinstance(metadata.required_warmup_bars, int)
        or not isinstance(metadata.available_warmup_bars, int)
        or metadata.required_warmup_bars < 0
        or metadata.available_warmup_bars < 0
    ):
        issues.append(
            CausalityIssue(
                "WARMUP_METADATA_INVALID", "strategy", None,
                "warm-up bar counts must be non-negative integers", False,
            )
        )
    elif metadata.available_warmup_bars < metadata.required_warmup_bars:
        issues.append(
            CausalityIssue(
                "WARMUP_INSUFFICIENT", "strategy", None,
                f"{metadata.available_warmup_bars} bars available; "
                f"{metadata.required_warmup_bars} required", True,
            )
        )

    for observation in metadata.observations:
        try:
            opened = _utc(observation.source_open_utc)
            closed = _utc(observation.source_close_utc)
            available = _utc(observation.available_at_utc)
            decision = _utc(observation.decision_at_utc)
        except (TypeError, ValueError) as exc:
            issues.append(
                CausalityIssue(
                    "TIMESTAMP_METADATA_INVALID", observation.rule_id,
                    observation.decision_at_utc, str(exc), False,
                )
            )
            continue

        seconds = _TIMEFRAME_SECONDS.get(observation.timeframe)
        if seconds is None:
            issues.append(
                CausalityIssue(
                    "TIMEFRAME_METADATA_UNSUPPORTED", observation.rule_id,
                    observation.decision_at_utc,
                    f"unsupported timeframe {observation.timeframe!r}", False,
                )
            )
        elif (
            closed - opened != timedelta(seconds=seconds)
            or int(opened.timestamp()) % seconds != 0
            or available < closed
        ):
            issues.append(
                CausalityIssue(
                    "TIMEFRAME_ALIGNMENT", observation.rule_id,
                    observation.decision_at_utc,
                    "bar boundaries or availability do not match the declared timeframe",
                    True,
                )
            )
        if opened > decision or closed > decision or available > decision:
            issues.append(
                CausalityIssue(
                    "LOOKAHEAD", observation.rule_id, observation.decision_at_utc,
                    "the source bar was not closed and available at the decision timestamp",
                    True,
                )
            )

    if any(issue.conclusive_violation for issue in issues):
        verdict = CausalityVerdict.REJECT
    elif issues:
        verdict = CausalityVerdict.INCONCLUSIVE
    else:
        verdict = CausalityVerdict.PASS
    return CausalityResult(verdict, tuple(issues))
