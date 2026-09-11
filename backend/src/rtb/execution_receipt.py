"""Stdlib-only canonical JSON primitives for persisted execution receipts."""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import UTC, datetime, timedelta
from typing import Any

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def parse_canonical_object(value: str) -> dict[str, Any]:
    """Parse one canonical JSON object, rejecting duplicate keys and non-finite values."""
    if not isinstance(value, str):
        raise ValueError("receipt JSON must be text")

    def reject_constant(token: str) -> None:
        raise ValueError(f"non-finite JSON value {token!r}")

    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, item in pairs:
            if key in result:
                raise ValueError("receipt JSON has duplicate object keys")
            result[key] = item
        return result

    try:
        payload = json.loads(value, object_pairs_hook=unique_object, parse_constant=reject_constant)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("receipt JSON is malformed") from exc
    if not isinstance(payload, dict):
        raise ValueError("receipt JSON must be an object")
    _require_finite(payload)
    if canonical_json(payload) != value:
        raise ValueError("receipt JSON is not canonical")
    return payload


def canonical_json(payload: object) -> str:
    """Return the single persisted JSON representation used by receipt evidence."""
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    )


def canonical_sha256(payload_json: str) -> str:
    """Return the digest of canonical persisted receipt bytes."""
    parse_canonical_object(payload_json)
    return hashlib.sha256(payload_json.encode("utf-8")).hexdigest()


def valid_sha256(value: object) -> bool:
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


def parse_canonical_utc(value: object) -> datetime:
    """Parse the exact UTC timestamp form used in receipt evidence."""
    if not isinstance(value, str):
        raise ValueError("receipt timestamp is malformed")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("receipt timestamp is malformed") from exc
    if (
        parsed.tzinfo is None
        or parsed.utcoffset() != timedelta(0)
        or parsed.microsecond != 0
        or parsed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") != value
    ):
        raise ValueError("timestamp is not an exactly representable UTC instant")
    return parsed.astimezone(UTC)


def _require_finite(value: object) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("receipt JSON contains a non-finite value")
    if isinstance(value, dict):
        for item in value.values():
            _require_finite(item)
    elif isinstance(value, list):
        for item in value:
            _require_finite(item)
