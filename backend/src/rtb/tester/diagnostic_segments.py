"""Independent, sanitized tick-segment evidence for diagnostic composition.

This adapter does not authorize an MT5 connection or establish OOS disjointness.
Those checks must precede invoking it.
"""

from collections.abc import Callable
from datetime import datetime

from rtb.tester.attestation import copy_ticks_range_evidence
from rtb.tester.tick_divergence import (
    CanonicalTickSegmentAccumulator,
    TickSegmentStreamEvidence,
    compare_tick_segment_evidence,
    parse_tick_segment_evidence_json,
)


def read_independent_segments(
    copy_ticks_range: Callable[..., object], *, symbol: str, timeframe: str,
    start_utc: datetime, end_utc: datetime,
) -> TickSegmentStreamEvidence:
    """Read an exact end-exclusive scope and return only canonical digests."""
    expected = CanonicalTickSegmentAccumulator(
        symbol=symbol, timeframe=timeframe, start_utc=start_utc, end_utc=end_utc,
    ).finish()
    stream = copy_ticks_range_evidence(
        copy_ticks_range, symbol=symbol, timeframe=timeframe,
        start_utc=start_utc, end_utc=end_utc, selection_flags=-1,
    )
    if stream.segment_evidence_json is None:
        raise ValueError("independent segment evidence is unavailable")
    segments = parse_tick_segment_evidence_json(stream.segment_evidence_json)
    # Comparison validates canonical bounds and identity; content need not match empty scope.
    compare_tick_segment_evidence(expected, segments)
    return segments
