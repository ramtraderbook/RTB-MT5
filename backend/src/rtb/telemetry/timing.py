"""Monotonic duration measurement for pipeline telemetry."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass(slots=True)
class MonotonicTimer:
    clock_ns: Callable[[], int] = field(default=time.monotonic_ns)
    _started_ns: int = field(init=False)

    def __post_init__(self) -> None:
        self._started_ns = self.clock_ns()

    def elapsed_ms(self) -> int:
        return max(0, (self.clock_ns() - self._started_ns) // 1_000_000)


__all__ = ["MonotonicTimer"]
