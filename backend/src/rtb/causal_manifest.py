"""Canonical validation for professional causal dependency manifests."""

from __future__ import annotations

from collections.abc import Iterable
from types import MappingProxyType

CAUSAL_TIMEFRAME_SECONDS = MappingProxyType({
    "M1": 60,
    "M5": 300,
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H4": 14400,
    "D1": 86400,
})


def require_valid_causal_manifest(
    manifest: Iterable[tuple[object, object, object]],
) -> tuple[tuple[str, str, int], ...]:
    """Return one exact valid manifest; an empty price-series plan is valid."""

    try:
        entries = tuple(manifest)
    except TypeError as exc:
        raise ValueError("causal dependency manifest is malformed") from exc
    canonical: list[tuple[str, str, int]] = []
    for entry in entries:
        if not isinstance(entry, tuple) or len(entry) != 3:
            raise ValueError("causal dependency manifest entry is malformed")
        indicator, timeframe, warmup = entry
        if (
            type(indicator) is not str
            or not indicator
            or indicator.strip() != indicator
            or type(timeframe) is not str
            or timeframe not in CAUSAL_TIMEFRAME_SECONDS
            or type(warmup) is not int
            or warmup <= 0
        ):
            raise ValueError("causal dependency manifest entry is malformed")
        canonical.append((indicator, timeframe, warmup))
    keys = [(indicator, timeframe) for indicator, timeframe, _warmup in canonical]
    if len(keys) != len(set(keys)):
        raise ValueError("causal dependency manifest contains duplicates")
    return tuple(canonical)
