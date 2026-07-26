"""Diagnostic-log parser (change `rtb-flow-generation-front`, Slice 3,
design § "Diagnostic-log parser").

Turns the raw text a diagnostic-mode backtest printed (via
`Signal_Log()`, `backend/mql5/kernel/SignalLogger.mqh`, unmodified) into
typed, deterministically-ordered `DiagnosticRecord`s, then a narrower
typed view, `SignalEvalRecord`, for the one event type this slice
defines a payload contract for (`SIGNAL_EVAL`).

Pure, no IO, no clock -- `parse_diagnostic_log()` takes already-read
text; the caller (e.g. a future real adapter) does the actual
file/log read. Fail-closed on any line that carries the `RTB|` marker
but does not fully match the 4-field shape, and on any kernel-version
mismatch -- mirrors `rtb.tester.report.parse_report()`'s own "never
return a partial result" discipline: a malformed/tampered/truncated
line is NEVER silently skipped or partially trusted, only an ordinary
non-`RTB|`-marked Journal noise line is.

## Line recognition (tolerant of MT5's own log-line prefix)

A real MT5 Journal/tester log line is not bare -- MT5 itself prepends a
timestamp/thread column before any `Print()`/`PrintFormat()` payload
(e.g. `2024.01.02 10:00:05.123   Core 1   RTB|1.0.0|SIGNAL_EVAL|...`).
This parser therefore does not anchor `^RTB\\|` -- it searches for the
literal substring `"RTB|"` ANYWHERE in each line; when absent, the line
is ordinary Journal noise and is silently skipped; when present, the
remainder from that point onward MUST match
`RTB\\|([^|]*)\\|([^|]*)\\|(.*)` (version, event, payload -- `payload`
is greedy-to-end-of-line, so a payload value itself containing a
literal `|` is still captured whole, never truncated). A line that
carries the marker but does not match this shape raises
`DiagnosticParseError` immediately.

## Payload grammar

`key1=value1;key2=value2;...` -- segments split on `;`, each split on
the FIRST `=` (so a value containing `=` is preserved whole). A segment
with no `=` at all, or a key repeated within one payload, raises
`DiagnosticParseError` (ambiguous -- never silently keeps the first or
last occurrence).
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from rtb.flow.errors import DiagnosticParseError

__all__ = [
    "DiagnosticRecord",
    "SignalDecision",
    "SignalEvalRecord",
    "extract_signal_evals",
    "parse_diagnostic_log",
]

# Not `^`-anchored (see module docstring, "Line recognition") -- a real
# MT5 Journal/tester log line is always prefixed by MT5's own
# timestamp/thread columns before the `Print()` payload reaches the
# page; anchoring to line start would silently match nothing against
# genuine real-terminal output.
_RTB_LINE_PATTERN = re.compile(r"RTB\|([^|]*)\|([^|]*)\|(.*)")

_RTB_MARKER = "RTB|"

# The exact reserved key set every `SIGNAL_EVAL` payload MUST carry
# (design § "SIGNAL_EVAL -- the one payload contract this slice
# defines"), plus zero or more indicator-reading keys (everything
# else).
_SIGNAL_EVAL_EVENT = "SIGNAL_EVAL"
_RESERVED_SIGNAL_EVAL_KEYS: tuple[str, ...] = (
    "bar_time",
    "shift",
    "signal",
    "own_count",
    "max_positions",
    "lot",
)


class SignalDecision(StrEnum):
    """The decision one `SIGNAL_EVAL` evaluation reached (design §
    "SIGNAL_EVAL", the `signal` reserved key)."""

    NONE = "none"
    LONG = "long"
    SHORT = "short"


@dataclass(frozen=True, slots=True)
class DiagnosticRecord:
    """One `RTB|<version>|<event>|<payload>` line, parsed (design §
    "Diagnostic-log parser"). `sequence` is 1-based, counted among
    RTB-marked lines only (ordinary Journal noise is never counted).
    `fields` preserves the payload's own key insertion order."""

    sequence: int
    event: str
    fields: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class SignalEvalRecord:
    """One `SIGNAL_EVAL` event, reserved keys extracted and
    type-coerced, every other payload key carried as a `conditions`
    indicator reading (design § "SIGNAL_EVAL"). `sequence` is the
    SAME value as the originating `DiagnosticRecord.sequence` -- a
    `SignalEvalRecord.sequence` still cross-references the full raw
    log for forensics/traceability."""

    sequence: int
    bar_time: str
    shift: int
    signal: SignalDecision
    own_count: int
    max_positions: int
    lot: float
    conditions: Mapping[str, float]


def _parse_finite_float(raw: str) -> float:
    """`float()` that refuses every non-finite result.

    Python's builtin accepts `"nan"`, `"inf"`, `"-infinity"` (all
    case-insensitively) and silently overflows an oversized literal such
    as `"1e400"` to infinity -- none of which raises `ValueError`. Every
    one of those is a MALFORMED reading for this contract, and letting
    them through defeats the fail-closed guarantee downstream: NaN in
    particular compares false against EVERY bound, so a NaN `lot` slips
    past `rtb.flow.semantics`'s min/max risk-sizing checks without ever
    being recorded as a violation. Raises `ValueError` so both call
    sites' existing `except ValueError` handlers map it to a
    `DiagnosticParseError` unchanged."""
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError(f"{raw!r} is not a finite number")
    return value


def _parse_payload(payload: str, *, line: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for segment in payload.split(";"):
        if "=" not in segment:
            raise DiagnosticParseError(
                f"payload segment {segment!r} has no '=' -- ambiguous key/value shape: {line!r}"
            )
        key, _sep, value = segment.partition("=")
        if key in fields:
            raise DiagnosticParseError(
                f"payload key {key!r} is repeated within one payload -- ambiguous which "
                f"occurrence is authoritative: {line!r}"
            )
        fields[key] = value
    return fields


def parse_diagnostic_log(
    text: str, *, expected_kernel_version: str
) -> tuple[DiagnosticRecord, ...]:
    """Parse `text` (an already-read diagnostic-mode log) into a
    deterministically-ordered tuple of `DiagnosticRecord` (design §
    "Diagnostic-log parser"). Raises `DiagnosticParseError` on any
    `RTB|`-marked line that does not match the 4-field shape, on a
    kernel-version mismatch, or on a payload-grammar violation. Every
    other line (no `"RTB|"` substring at all) is silently skipped as
    ordinary Journal noise."""
    records: list[DiagnosticRecord] = []
    sequence = 0
    for line in text.splitlines():
        if _RTB_MARKER not in line:
            continue
        match = _RTB_LINE_PATTERN.search(line)
        if match is None:
            raise DiagnosticParseError(
                f"line carries the 'RTB|' marker but does not match the expected "
                f"'RTB|<version>|<event>|<payload>' shape: {line!r}"
            )
        version, event, payload = match.groups()
        if version != expected_kernel_version:
            raise DiagnosticParseError(
                f"line declares kernel version {version!r}, expected "
                f"{expected_kernel_version!r} -- a stale/tampered kernel copy is never "
                f"silently treated as evidence: {line!r}"
            )
        fields = _parse_payload(payload, line=line)
        sequence += 1
        records.append(DiagnosticRecord(sequence=sequence, event=event, fields=fields))
    return tuple(records)


def _parse_reserved_int(fields: Mapping[str, str], key: str, *, sequence: int) -> int:
    try:
        return int(fields[key])
    except ValueError as exc:
        raise DiagnosticParseError(
            f"SIGNAL_EVAL record (sequence={sequence}) has a malformed {key!r} value "
            f"{fields[key]!r}: expected an integer"
        ) from exc


def extract_signal_evals(records: tuple[DiagnosticRecord, ...]) -> tuple[SignalEvalRecord, ...]:
    """Filter `records` to `event == "SIGNAL_EVAL"` and extract every
    reserved key, type-coerced, plus every other payload key as a
    `float` `conditions` reading (design § "SIGNAL_EVAL"). Preserves
    each record's original `sequence`. Raises `DiagnosticParseError` on
    any reserved-key missing/malformed value, or a non-numeric extra
    (non-reserved) key. Non-`SIGNAL_EVAL` events are silently skipped
    (they exist in the raw `DiagnosticRecord` stream for future
    extension; this slice defines and consumes only `SIGNAL_EVAL`)."""
    signal_evals: list[SignalEvalRecord] = []
    for record in records:
        if record.event != _SIGNAL_EVAL_EVENT:
            continue

        missing = [key for key in _RESERVED_SIGNAL_EVAL_KEYS if key not in record.fields]
        if missing:
            raise DiagnosticParseError(
                f"SIGNAL_EVAL record (sequence={record.sequence}) is missing reserved "
                f"key(s) {missing!r}: {dict(record.fields)!r}"
            )

        bar_time = record.fields["bar_time"]
        shift = _parse_reserved_int(record.fields, "shift", sequence=record.sequence)
        own_count = _parse_reserved_int(record.fields, "own_count", sequence=record.sequence)
        max_positions = _parse_reserved_int(
            record.fields, "max_positions", sequence=record.sequence
        )

        signal_raw = record.fields["signal"]
        try:
            signal = SignalDecision(signal_raw)
        except ValueError as exc:
            raise DiagnosticParseError(
                f"SIGNAL_EVAL record (sequence={record.sequence}) has an unrecognized "
                f"'signal' value {signal_raw!r}: expected one of "
                f"{[member.value for member in SignalDecision]!r}"
            ) from exc

        try:
            lot = _parse_finite_float(record.fields["lot"])
        except ValueError as exc:
            raise DiagnosticParseError(
                f"SIGNAL_EVAL record (sequence={record.sequence}) has a malformed 'lot' "
                f"value {record.fields['lot']!r}: expected a finite float"
            ) from exc

        conditions: dict[str, float] = {}
        for key, value in record.fields.items():
            if key in _RESERVED_SIGNAL_EVAL_KEYS:
                continue
            try:
                conditions[key] = _parse_finite_float(value)
            except ValueError as exc:
                raise DiagnosticParseError(
                    f"SIGNAL_EVAL record (sequence={record.sequence}) has a non-numeric or "
                    f"non-finite extra key {key!r} value {value!r}: this contract has no "
                    "concept of a free-text extra field on a SIGNAL_EVAL line"
                ) from exc

        signal_evals.append(
            SignalEvalRecord(
                sequence=record.sequence,
                bar_time=bar_time,
                shift=shift,
                signal=signal,
                own_count=own_count,
                max_positions=max_positions,
                lot=lot,
                conditions=conditions,
            )
        )
    return tuple(signal_evals)
