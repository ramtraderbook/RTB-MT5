from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

from rtb.tester.attestation import (
    CANONICAL_TICK_FIELDS,
    TickRecord,
    canonical_tick_record_and_field_bytes,
)

_MODULUS = 1 << 256
_MAX_COUNT = (1 << 64) - 1
TICK_SEGMENT_EVIDENCE_SCHEMA = "rtb.tick-segment-evidence/v2"


class TickSegmentError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class DailyReachability:
    """Bounded UTC-day extrema from the two validated streams.

    This intentionally contains only extrema, never tick payloads.  It is an
    upper-bound input: a level in either source envelope may have been
    reachable, not proof that an operation was affected.
    """

    day: str
    source_bid_min: float
    source_bid_max: float
    independent_bid_min: float
    independent_bid_max: float
    source_ask_min: float
    source_ask_max: float
    independent_ask_min: float
    independent_ask_max: float

    def envelopes(self) -> tuple[tuple[float, float], ...]:
        values = (
            self.source_bid_min, self.source_bid_max,
            self.independent_bid_min, self.independent_bid_max,
            self.source_ask_min, self.source_ask_max,
            self.independent_ask_min, self.independent_ask_max,
        )
        if (not re.fullmatch(r"\d{4}-\d{2}-\d{2}", self.day)
                or any(isinstance(value, bool) or not isinstance(value, (int, float))
                       for value in values)
                or self.source_bid_min > self.source_bid_max
                or self.independent_bid_min > self.independent_bid_max
                or self.source_ask_min > self.source_ask_max
                or self.independent_ask_min > self.independent_ask_max):
            raise TickSegmentError("daily reachability evidence is malformed")
        return (
            (self.source_bid_min, self.source_bid_max),
            (self.independent_bid_min, self.independent_bid_max),
            (self.source_ask_min, self.source_ask_max),
            (self.independent_ask_min, self.independent_ask_max),
        )


@dataclass(frozen=True, slots=True)
class ExposureOperation:
    """Canonical operation facts used only for conservative exposure analysis."""

    operation_id: str
    opened_at: datetime
    closed_at: datetime | None
    active_levels: tuple[float, ...]
    evidence_complete: bool = True


@dataclass(frozen=True, slots=True)
class ExposureAnalysis:
    potentially_exposed_ids: tuple[str, ...]
    no_exposure: bool


@dataclass(frozen=True, slots=True)
class DivergenceWeights:
    net_profit_numerator: float
    gross_profit_numerator: float
    gross_loss_numerator: float
    net_profit_fraction: float | None
    gross_profit_fraction: float | None
    gross_loss_fraction: float | None


def analyze_exposure(
    divergent_day: str, reachability: DailyReachability, operations: Iterable[ExposureOperation],
) -> ExposureAnalysis:
    """Return a deterministic upper bound; missing proof is potentially exposed."""
    envelopes = reachability.envelopes()
    potential: list[str] = []
    for operation in operations:
        if not operation.operation_id or operation.opened_at.tzinfo is None:
            raise TickSegmentError("operation exposure input is malformed")
        if operation.closed_at is not None and operation.closed_at < operation.opened_at:
            raise TickSegmentError("operation lifecycle is malformed")
        # Callers pre-filter lifecycle overlap with the exact UTC interval.  A
        # malformed/incomplete operation is never permitted to become safe.
        levels = operation.active_levels
        reachable = any(
            low <= level <= high
            for level in levels
            for low, high in envelopes
            if isinstance(level, (int, float))
        )
        if not operation.evidence_complete or not levels or reachable:
            potential.append(operation.operation_id)
    identifiers = tuple(dict.fromkeys(potential))
    return ExposureAnalysis(identifiers, not identifiers)


def calculate_divergence_weights(
    total_net_profit: float, total_gross_profit: float, total_gross_loss: float,
    overlapping_profits: Iterable[float],
) -> DivergenceWeights:
    """Conservative lifecycle attribution with unavailable zero denominators."""
    totals = (total_net_profit, total_gross_profit, total_gross_loss)
    profits = tuple(overlapping_profits)
    if any(not isinstance(value, (int, float)) for value in (*totals, *profits)):
        raise TickSegmentError("divergence weight input is malformed")
    net = sum(profits)
    gross_profit = sum(value for value in profits if value > 0)
    gross_loss = abs(sum(value for value in profits if value < 0))
    def fraction(numerator: float, denominator: float) -> float | None:
        return None if denominator == 0 else numerator / abs(denominator)
    return DivergenceWeights(
        net, gross_profit, gross_loss,
        fraction(net, total_net_profit),
        fraction(gross_profit, total_gross_profit),
        fraction(gross_loss, total_gross_loss),
    )


@dataclass(frozen=True, slots=True)
class TickSegmentEvidence:
    start_utc: str
    end_utc: str
    count: int
    ordered_digest: str
    multiset_digest: str
    fields: dict[str, tuple[int, str]]


@dataclass(frozen=True, slots=True)
class TickSegmentStreamEvidence:
    schema: str
    symbol: str
    timeframe: str
    start_utc: str
    end_utc: str
    segments: tuple[TickSegmentEvidence, ...]

    def canonical_json(self) -> str:
        return json.dumps(dataclasses.asdict(self), sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class SegmentDifference:
    classification: str
    differing_fields: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TickSegmentComparison:
    classification: str
    segments: tuple[SegmentDifference, ...]
    first_divergent_segment: int | None
    divergent_segment_count: int


def parse_tick_segment_evidence_json(raw: str) -> TickSegmentStreamEvidence:
    try:
        payload = json.loads(raw)
        segments = tuple(
            TickSegmentEvidence(
                item["start_utc"], item["end_utc"], item["count"],
                item["ordered_digest"], item["multiset_digest"],
                {name: tuple(item["fields"][name]) for name in CANONICAL_TICK_FIELDS})
            for item in payload.pop("segments"))
        evidence = TickSegmentStreamEvidence(segments=segments, **payload)
    except (AttributeError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise TickSegmentError("tick segment evidence JSON is malformed") from exc
    _validate_segments(evidence)
    return evidence


class _CommutativeDigest:
    def __init__(self, domain: bytes) -> None:
        self.domain, self.count, self.total = domain, 0, 0
    def update(self, value: bytes) -> None:
        if self.count == _MAX_COUNT:
            raise TickSegmentError("tick segment count exceeds uint64")
        item = hashlib.sha256(self.domain + b"\0" + value).digest()
        self.total = (self.total + int.from_bytes(item)) % _MODULUS
        self.count += 1
    def update_fixed_width(self, values: bytes, width: int) -> None:
        """Consume packed fixed-width values without constructing per-row domain objects."""
        if type(width) is not int or width <= 0 or len(values) % width:
            raise TickSegmentError("packed tick segment values are malformed")
        count = len(values) // width
        if self.count + count > _MAX_COUNT:
            raise TickSegmentError("tick segment count exceeds uint64")
        prefix = self.domain + b"\0"
        view = memoryview(values)
        total = self.total
        np = None
        if width == 8 and count:
            try:
                import numpy as np
            except ImportError:
                pass
        # Bound temporary grouping storage; preserve exact bits, including signed zero.
        block_bytes = 500_000 * width
        for start in range(0, len(values), block_bytes):
            block = view[start : start + block_bytes]
            if np is not None:
                unique, multiplicities = np.unique(
                    np.frombuffer(block, dtype=">u8"), return_counts=True)
                if len(unique) < len(block) // width:
                    for bits, multiplicity in zip(unique, multiplicities, strict=True):
                        value = int(bits).to_bytes(8, "big")
                        total += int(multiplicity) * int.from_bytes(
                            hashlib.sha256(prefix + value).digest())
                    continue
            for offset in range(0, len(block), width):
                total += int.from_bytes(
                    hashlib.sha256(prefix + block[offset : offset + width]).digest())
        self.total = total % _MODULUS
        self.count += count
    def finish(self) -> str:
        return hashlib.sha256(
            self.domain + self.count.to_bytes(8, "big") + self.total.to_bytes(32, "big")
        ).hexdigest()


class _SegmentAccumulator:
    def __init__(self) -> None:
        self.ordered = hashlib.sha256(b"rtb.tick-segment.ordered/v2")
        self.multiset = _CommutativeDigest(b"rtb.tick-segment.multiset/v2")
        self.fields = {
            name: _CommutativeDigest(f"rtb.tick-segment.field/{name}/v2".encode())
            for name in CANONICAL_TICK_FIELDS
        }
    def update(self, record: bytes, fields: dict[str, bytes]) -> None:
        self.ordered.update(record)
        self.multiset.update(record)
        for name, value in fields.items():
            self.fields[name].update(value)
    def update_numpy(self, records: object) -> None:
        """Consume canonical NumPy records in bulk while preserving v2 digests exactly."""
        try:
            count = len(records)  # type: ignore[arg-type]
            raw = records.tobytes()  # type: ignore[attr-defined]
            names = tuple(records.dtype.names or ())  # type: ignore[attr-defined]
        except (AttributeError, TypeError, ValueError) as exc:
            raise TickSegmentError("packed tick segment records are malformed") from exc
        expected = ("kind", *CANONICAL_TICK_FIELDS)
        if names != expected or len(raw) != count * 57:
            raise TickSegmentError("packed tick segment records are malformed")
        self.ordered.update(raw)
        self.multiset.update_fixed_width(raw, 57)
        for name in CANONICAL_TICK_FIELDS:
            values = records[name].tobytes()  # type: ignore[index]
            self.fields[name].update_fixed_width(values, 8)
    def finish(self, start: datetime, end: datetime) -> TickSegmentEvidence:
        return TickSegmentEvidence(
            _instant(start), _instant(end), self.multiset.count, self.ordered.hexdigest(),
            self.multiset.finish(),
            {name: (item.count, item.finish()) for name, item in self.fields.items()},
        )


def _instant(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _require_scope(
    symbol: str, timeframe: str, start: datetime, end: datetime, max_segments: int
) -> tuple[tuple[datetime, datetime], ...]:
    if (not re.fullmatch(r"[A-Za-z0-9._#&+-]{1,64}", symbol)
            or not re.fullmatch(r"[A-Z0-9]{2,4}", timeframe)):
        raise TickSegmentError("tick segment identity is malformed")
    if (start.tzinfo is None or end.tzinfo is None or start.utcoffset() != timedelta(0)
            or end.utcoffset() != timedelta(0) or start >= end):
        raise TickSegmentError("tick segment window must be ordered UTC")
    if start.microsecond % 1000 or end.microsecond % 1000:
        raise TickSegmentError("tick segment window requires millisecond precision")
    if type(max_segments) is not int or max_segments <= 0:
        raise TickSegmentError("tick segment bound is invalid")
    result: list[tuple[datetime, datetime]] = []
    cursor = start
    while cursor < end:
        midnight = datetime.combine(cursor.date() + timedelta(days=1), time.min, tzinfo=UTC)
        result.append((cursor, min(midnight, end)))
        if len(result) > max_segments:
            raise TickSegmentError("tick segment bound would be exceeded")
        cursor = result[-1][1]
    return tuple(result)


class CanonicalTickSegmentAccumulator:
    """Bounded daily/partial segment evidence without retaining tick rows."""

    def __init__(self, *, symbol: str, timeframe: str, start_utc: datetime,
                 end_utc: datetime, max_segments: int = 2048) -> None:
        self.symbol, self.timeframe = symbol, timeframe
        self.start, self.end = start_utc, end_utc
        self.bounds = _require_scope(symbol, timeframe, start_utc, end_utc, max_segments)
        self.starts = tuple(item[0] for item in self.bounds)
        self.accumulators = tuple(_SegmentAccumulator() for _ in self.bounds)

    def update(self, tick: TickRecord) -> None:
        if not isinstance(tick, TickRecord):
            raise TickSegmentError("tick segment stream contains a malformed record")
        record, fields = canonical_tick_record_and_field_bytes(tick)
        instant = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(
            milliseconds=int.from_bytes(fields["time_msc"], signed=True))
        index = bisect_right(self.starts, instant) - 1
        if index < 0 or instant >= self.bounds[index][1]:
            raise TickSegmentError("tick segment stream contains a record outside its scope")
        self.accumulators[index].update(record, fields)

    def update_numpy(self, records: object, times_msc: object) -> None:
        """Partition ordered canonical NumPy records without per-tick Python objects."""
        try:
            import numpy as np

            times = np.asarray(times_msc)
            count = len(records)  # type: ignore[arg-type]
        except (TypeError, ValueError) as exc:
            raise TickSegmentError("packed tick segment records are malformed") from exc
        if times.ndim != 1 or len(times) != count:
            raise TickSegmentError("packed tick segment records are malformed")
        if not count:
            return
        epoch = datetime(1970, 1, 1, tzinfo=UTC)
        starts = np.array(
            [int((start - epoch).total_seconds() * 1000) for start, _end in self.bounds],
            dtype=np.int64,
        )
        ends = np.array(
            [int((end - epoch).total_seconds() * 1000) for _start, end in self.bounds],
            dtype=np.int64,
        )
        segment_indices = np.searchsorted(ends, times, side="right")
        if (
            np.any(segment_indices >= len(self.bounds))
            or np.any(times < starts[segment_indices])
        ):
            raise TickSegmentError("tick segment stream contains a record outside its scope")
        cursor = 0
        while cursor < count:
            index = int(segment_indices[cursor])
            stop = int(np.searchsorted(segment_indices, index, side="right"))
            self.accumulators[index].update_numpy(records[cursor:stop])  # type: ignore[index]
            cursor = stop

    def finish(self) -> TickSegmentStreamEvidence:
        evidence = tuple(item.finish(*bounds) for item, bounds in
                         zip(self.accumulators, self.bounds, strict=True))
        return TickSegmentStreamEvidence(
            TICK_SEGMENT_EVIDENCE_SCHEMA, self.symbol, self.timeframe, _instant(self.start),
            _instant(self.end), evidence)


def build_tick_segment_evidence(
    ticks: Iterable[TickRecord], *, symbol: str, timeframe: str,
    start_utc: datetime, end_utc: datetime, max_segments: int = 2048,
) -> TickSegmentStreamEvidence:
    accumulator = CanonicalTickSegmentAccumulator(
        symbol=symbol, timeframe=timeframe, start_utc=start_utc,
        end_utc=end_utc, max_segments=max_segments)
    for tick in ticks:
        accumulator.update(tick)
    return accumulator.finish()


def _fields(segment: TickSegmentEvidence) -> dict[str, tuple[int, str]]:
    if tuple(segment.fields) != CANONICAL_TICK_FIELDS:
        raise TickSegmentError("tick segment field evidence is malformed")
    return segment.fields


def _parse_instant(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise TickSegmentError("tick segment evidence bounds are malformed") from exc
    if parsed.utcoffset() != timedelta(0) or _instant(parsed) != value:
        raise TickSegmentError("tick segment evidence bounds are not canonical UTC")
    return parsed


def _valid_digest(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and not (set(value) - set("0123456789abcdef"))  # noqa: E501


def _validate_segments(value: TickSegmentStreamEvidence) -> None:
    if value.schema != TICK_SEGMENT_EVIDENCE_SCHEMA or not value.segments:
        raise TickSegmentError("tick segment evidence schema or domain is invalid")
    start, end = _parse_instant(value.start_utc), _parse_instant(value.end_utc)
    expected = _require_scope(value.symbol, value.timeframe, start, end, len(value.segments))
    if len(expected) != len(value.segments):
        raise TickSegmentError("tick segment evidence bounds are incomplete")
    for segment, bounds in zip(value.segments, expected, strict=True):
        fields = _fields(segment)
        if (segment.start_utc, segment.end_utc) != tuple(map(_instant, bounds)):
            raise TickSegmentError("tick segment evidence bounds overlap or are out of order")
        if (type(segment.count) is not int or not 0 <= segment.count <= _MAX_COUNT
                or not _valid_digest(segment.ordered_digest)
                or not _valid_digest(segment.multiset_digest)
                or any(type(item) is not tuple or len(item) != 2 or type(item[0]) is not int
                       or item[0] != segment.count or not _valid_digest(item[1])
                       for item in fields.values())):
            raise TickSegmentError("tick segment evidence components are malformed")


def compare_tick_segment_evidence(
    owned: TickSegmentStreamEvidence, independent: TickSegmentStreamEvidence,
) -> TickSegmentComparison:
    _validate_segments(owned)
    _validate_segments(independent)
    if (dataclasses.astuple(owned)[:-1] != dataclasses.astuple(independent)[:-1]
            or len(owned.segments) != len(independent.segments)):
        raise TickSegmentError("tick segment evidence identity differs")
    differences = []
    for left, right in zip(owned.segments, independent.segments, strict=True):
        if (left.start_utc, left.end_utc) != (right.start_utc, right.end_utc):
            raise TickSegmentError("tick segment evidence bounds overlap or are out of order")
        left_fields, right_fields = _fields(left), _fields(right)
        changed = tuple(name for name in CANONICAL_TICK_FIELDS if left_fields[name] != right_fields[name])  # noqa: E501
        same_order = left.ordered_digest == right.ordered_digest
        same_multiset = left.multiset_digest == right.multiset_digest
        if (same_order and (left.count != right.count or not same_multiset or changed)
                or same_multiset and changed):
            raise TickSegmentError("tick segment evidence components are contradictory")
        classification = (
            "MATCH" if left.count == right.count and same_order and same_multiset and not changed
            else "SUBSTITUTION" if left.count != right.count else "REORDER" if same_multiset
            else "FIELD_VALUE" if changed else "SUBSTITUTION"
        )
        differences.append(SegmentDifference(classification, changed))
    overall = next((kind for kind in ("SUBSTITUTION", "FIELD_VALUE", "REORDER")
                    if any(item.classification == kind for item in differences)), "MATCH")
    divergent = tuple(
        index for index, item in enumerate(differences) if item.classification != "MATCH"
    )
    return TickSegmentComparison(
        overall, tuple(differences), divergent[0] if divergent else None, len(divergent)
    )
