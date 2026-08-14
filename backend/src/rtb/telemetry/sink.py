"""Fail-open observers for canonical pipeline events."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Protocol

from rtb.telemetry.models import PipelineEvent


class TelemetrySink(Protocol):
    def emit(self, event: PipelineEvent) -> None: ...


class NullTelemetrySink:
    def emit(self, event: PipelineEvent) -> None:
        del event


@dataclass(slots=True)
class RecordingTelemetrySink:
    events: list[PipelineEvent] = field(default_factory=list)

    def emit(self, event: PipelineEvent) -> None:
        self.events.append(event)


@dataclass(frozen=True, slots=True)
class JsonLoggingTelemetrySink:
    logger: logging.Logger = logging.getLogger("rtb.telemetry")

    def emit(self, event: PipelineEvent) -> None:
        self.logger.info("pipeline_event=%s", event.to_json())


DEFAULT_TELEMETRY_SINK = JsonLoggingTelemetrySink()


def emit_safely(sink: TelemetrySink, event: PipelineEvent) -> None:
    """Observe without allowing telemetry failure to change domain behavior."""

    try:
        sink.emit(event)
    except Exception:  # noqa: BLE001 - observer failures are deliberately isolated
        logging.getLogger("rtb.telemetry").warning(
            "pipeline telemetry emission failed", exc_info=False
        )


__all__ = [
    "DEFAULT_TELEMETRY_SINK",
    "JsonLoggingTelemetrySink",
    "NullTelemetrySink",
    "RecordingTelemetrySink",
    "TelemetrySink",
    "emit_safely",
]
