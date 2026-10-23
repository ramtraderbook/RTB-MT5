"""Pure causal preflight checks; no tester process or database access."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from rtb.broker_clock import BrokerClock, broker_local_to_utc
from rtb.causal_manifest import (
    CAUSAL_TIMEFRAME_SECONDS,
    require_valid_causal_manifest,
)
from rtb.causality.models import (
    CausalDependency,
    CausalityIssue,
    CausalityResult,
    CausalityVerdict,
    CausalRunIdentity,
    StrategyCausalityMetadata,
)


def _utc(text: str) -> datetime:
    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    value = datetime.fromisoformat(normalized)
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError(f"timestamp {text!r} is not explicitly UTC")
    return value


def _canonical_utc(text: str) -> datetime:
    value = _utc(text)
    if value.isoformat(timespec="seconds").replace("+00:00", "Z") != text:
        raise ValueError(f"timestamp {text!r} is not canonical UTC")
    return value


def _calendar_aligned(opened: datetime, closed: datetime, seconds: int,
                      clock: BrokerClock | None) -> bool:
    if clock is None:
        return (closed - opened == timedelta(seconds=seconds)
                and int(opened.timestamp()) % seconds == 0)
    # Bar geometry belongs to the authenticated broker calendar, while all
    # availability/lookahead comparisons below remain actual UTC instants.
    local_open = (opened + clock.utc_offset_at(opened)).replace(tzinfo=None)
    local_close = (closed + clock.utc_offset_at(closed)).replace(tzinfo=None)
    try:
        if (broker_local_to_utc(local_open, clock) != opened
                or broker_local_to_utc(local_close, clock) != closed):
            return False
    except ValueError:
        return False  # ambiguous/nonexistent wall times never establish alignment
    return (local_close - local_open == timedelta(seconds=seconds)
            and local_open.microsecond == 0
            and int(local_open.replace(tzinfo=UTC).timestamp()) % seconds == 0)


def _validate_causality(
    metadata: StrategyCausalityMetadata, *, observations_required: bool,
    broker_clock: BrokerClock | None = None,
) -> CausalityResult:
    issues: list[CausalityIssue] = []
    if observations_required and not metadata.observations:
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

        seconds = CAUSAL_TIMEFRAME_SECONDS.get(observation.timeframe)
        if seconds is None:
            issues.append(
                CausalityIssue(
                    "TIMEFRAME_METADATA_UNSUPPORTED", observation.rule_id,
                    observation.decision_at_utc,
                    f"unsupported timeframe {observation.timeframe!r}", False,
                )
            )
        elif (
            not _calendar_aligned(opened, closed, seconds, broker_clock)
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


def validate_causality(metadata: StrategyCausalityMetadata) -> CausalityResult:
    return _validate_causality(
        metadata, observations_required=True, broker_clock=metadata.broker_clock,
    )


def validate_professional_causality(
    metadata: StrategyCausalityMetadata,
    *,
    identity: CausalRunIdentity | None,
    manifest: tuple[CausalDependency, ...],
    expected_identity: CausalRunIdentity | None = None,
    semantics_version: int | None = None,
) -> CausalityResult:
    """Validate exact professional identity, coverage, order, and run window."""
    if semantics_version is None:
        semantics_version = 4 if metadata.broker_clock is not None else 3
    if semantics_version not in {2, 3, 4}:
        raise ValueError("unsupported causal validation semantics")

    base = _validate_causality(
        metadata, observations_required=bool(manifest),
        broker_clock=metadata.broker_clock if semantics_version == 4 else None,
    )
    issues = list(base.issues)
    if semantics_version == 4 and manifest and metadata.broker_clock is None:
        issues.append(CausalityIssue(
            "BROKER_CLOCK_METADATA_MISSING", "strategy", None,
            "v4 alignment requires the authenticated broker calendar", False,
        ))
    if semantics_version < 4 and metadata.broker_clock is not None:
        issues.append(CausalityIssue(
            "BROKER_CLOCK_METADATA_UNEXPECTED", "strategy", None,
            "legacy causal semantics cannot consume a broker calendar", False,
        ))
    window_from: datetime | None = None
    window_to: datetime | None = None
    if expected_identity is None:
        issues.append(CausalityIssue(
            "EXPECTED_RUN_IDENTITY_MISSING", "run", None,
            "professional validation requires an independently supplied run identity",
            False,
        ))
    if identity is None:
        issues.append(CausalityIssue(
            "RUN_IDENTITY_MISSING", "run", None,
            "professional causal evidence requires an exact run identity", False,
        ))
    else:
        try:
            identity.canonical_json()
            window_from = _canonical_utc(identity.window_from_utc)
            window_to = _canonical_utc(identity.window_to_utc)
            if window_from >= window_to:
                raise ValueError("attested run window is empty or reversed")
        except (TypeError, ValueError) as exc:
            issues.append(CausalityIssue(
                "RUN_IDENTITY_INVALID", "run", None, str(exc), False,
            ))
        if expected_identity is not None and identity != expected_identity:
            issues.append(CausalityIssue(
                "RUN_IDENTITY_MISMATCH", "run", None,
                "causal evidence belongs to different professional work", True,
            ))

    expected = tuple((item.indicator, item.timeframe) for item in manifest)
    observed = tuple((item.rule_id, item.timeframe) for item in metadata.observations)
    try:
        require_valid_causal_manifest(
            (item.indicator, item.timeframe, item.required_warmup_bars) for item in manifest
        )
    except (TypeError, ValueError):
        issues.append(CausalityIssue(
            "DEPENDENCY_MANIFEST_INVALID", "manifest", None,
            "manifest must contain unique supported indicator/timeframe entries", False,
        ))
    else:
        if not manifest and (
            metadata.required_warmup_bars != 0
            or metadata.available_warmup_bars != 0
            or metadata.observations
        ):
            issues.append(CausalityIssue(
                "EMPTY_DEPENDENCY_METADATA_INVALID", "manifest", None,
                "empty manifest requires exact zero warm-up metadata and no observations", False,
            ))
    if (
        not any(issue.rule == "DEPENDENCY_MANIFEST_INVALID" for issue in issues)
        and observed != expected
    ):
        issues.append(CausalityIssue(
            "DEPENDENCY_COVERAGE_INVALID", "manifest", None,
            "observations must match every manifest entry exactly once and in order", False,
        ))
    else:
        for dependency, observation in zip(manifest, metadata.observations, strict=True):
            available = observation.available_warmup_bars
            if type(available) is not int or available < dependency.required_warmup_bars:
                issues.append(CausalityIssue(
                    "DEPENDENCY_WARMUP_INSUFFICIENT", dependency.indicator,
                    observation.decision_at_utc,
                    f"{available!r} bars available; {dependency.required_warmup_bars} required",
                    True,
                ))

    previous_decision: datetime | None = None
    for observation in metadata.observations:
        try:
            opened = _canonical_utc(observation.source_open_utc)
            closed = _canonical_utc(observation.source_close_utc)
            available = _canonical_utc(observation.available_at_utc)
            decision = _canonical_utc(observation.decision_at_utc)
        except (TypeError, ValueError) as exc:
            issues.append(CausalityIssue(
                "CANONICAL_TIMESTAMP_INVALID", observation.rule_id,
                observation.decision_at_utc, str(exc), False,
            ))
            continue
        if semantics_version == 2:
            if not (closed <= available <= decision):
                issues.append(CausalityIssue(
                    "OBSERVATION_TIME_ORDER_INVALID", observation.rule_id,
                    observation.decision_at_utc,
                    "source close, availability, and decision must be ordered", True,
                ))
            if previous_decision is not None and decision < previous_decision:
                issues.append(CausalityIssue(
                    "DECISION_ORDER_INVALID", observation.rule_id,
                    observation.decision_at_utc, "decision timestamps must be monotonic", False,
                ))
            previous_decision = decision
            if window_from is not None and window_to is not None and not (
                window_from <= opened <= closed <= available <= decision <= window_to
            ):
                issues.append(CausalityIssue(
                    "ATTESTED_WINDOW_VIOLATION", observation.rule_id,
                    observation.decision_at_utc,
                    "observation is outside the attested professional run window", True,
                ))
        else:
            if not (opened <= closed <= available <= decision):
                issues.append(CausalityIssue(
                    "OBSERVATION_TIME_ORDER_INVALID", observation.rule_id,
                    observation.decision_at_utc,
                    "source open, close, availability, and decision must be ordered", True,
                ))
            if window_from is not None and window_to is not None and not (
                window_from <= decision <= window_to
            ):
                issues.append(CausalityIssue(
                    "ATTESTED_WINDOW_VIOLATION", observation.rule_id,
                    observation.decision_at_utc,
                    "decision is outside the attested professional run window", True,
                ))

    if any(issue.conclusive_violation for issue in issues):
        verdict = CausalityVerdict.REJECT
    elif issues:
        verdict = CausalityVerdict.INCONCLUSIVE
    else:
        verdict = CausalityVerdict.PASS
    return CausalityResult(verdict, tuple(issues))
