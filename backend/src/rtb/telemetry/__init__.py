"""Public structured telemetry contracts."""

from rtb.telemetry.models import EventOutcome, PipelineEvent, TelemetryReason
from rtb.telemetry.sink import (
    DEFAULT_TELEMETRY_SINK,
    JsonLoggingTelemetrySink,
    NullTelemetrySink,
    RecordingTelemetrySink,
    TelemetrySink,
    emit_safely,
)
from rtb.telemetry.timing import MonotonicTimer

__all__ = [
    "DEFAULT_TELEMETRY_SINK",
    "EventOutcome",
    "JsonLoggingTelemetrySink",
    "MonotonicTimer",
    "NullTelemetrySink",
    "PipelineEvent",
    "RecordingTelemetrySink",
    "TelemetryReason",
    "TelemetrySink",
    "emit_safely",
]
