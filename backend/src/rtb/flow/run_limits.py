"""Immutable execution-policy values, not native execution authority."""

from dataclasses import dataclass

DEFAULT_TESTER_TIMEOUT_SECONDS = 300.0
DEFAULT_DIAGNOSTIC_CAPTURE_LIMIT_BYTES = 8 * 1024 * 1024
MAX_TESTER_TIMEOUT_SECONDS = 3600.0
MAX_DIAGNOSTIC_CAPTURE_LIMIT_BYTES = 128 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class TesterRunLimits:
    """Bounded per-run configuration; grants no permission to execute work."""

    timeout_seconds: float = DEFAULT_TESTER_TIMEOUT_SECONDS
    capture_limit_bytes: int = DEFAULT_DIAGNOSTIC_CAPTURE_LIMIT_BYTES

    def __post_init__(self) -> None:
        timeout = self.timeout_seconds
        # Check bounds before conversion so arbitrarily large integers refuse safely.
        # The positive bounded comparison also excludes NaN and both infinities.
        if type(timeout) not in (int, float) or not 0 < timeout <= MAX_TESTER_TIMEOUT_SECONDS:
            raise ValueError("timeout_seconds must be an int or float in (0, 3600]")
        capture = self.capture_limit_bytes
        if type(capture) is not int or not 0 < capture <= MAX_DIAGNOSTIC_CAPTURE_LIMIT_BYTES:
            raise ValueError("capture_limit_bytes must be an int in (0, 134217728]")
        object.__setattr__(self, "timeout_seconds", float(timeout))


DEFAULT_TESTER_RUN_LIMITS = TesterRunLimits()
