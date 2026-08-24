"""Bounded provider diagnostics shared by owned MT5 evidence readers."""

from __future__ import annotations

import re
from collections.abc import Callable

_PRIVATE_PATH = re.compile(r"(?i)\b[a-z]:[\\/][^\s,;]+")
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(password|passwd|token|secret|login|account)\b\s*[:=]\s*[^\s,;]+"
)
_LONG_NUMBER = re.compile(r"\b\d{6,}\b")
_IP_ADDRESS = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def sanitized_provider_text(value: object, *, limit: int = 160) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value))
    text = _PRIVATE_PATH.sub("[path]", text)
    text = _SECRET_ASSIGNMENT.sub(lambda match: f"{match.group(1)}=[redacted]", text)
    text = _IP_ADDRESS.sub("[ip]", text)
    text = _LONG_NUMBER.sub("[number]", text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def sanitized_mt5_last_error(last_error: Callable[[], object]) -> str:
    try:
        error = last_error()
    except Exception:  # noqa: BLE001 - diagnostics must not hide the primary failure
        return "code=unknown, message='unavailable'"
    if not isinstance(error, tuple) or len(error) < 2:
        return "code=unknown, message='unavailable'"
    code = sanitized_provider_text(error[0], limit=24)
    message = sanitized_provider_text(error[1])
    return f"code={code}, message={message!r}"
