"""Where generated operator reports live on disk.

A LEAF: this module imports nothing from `rtb`, exactly like
`rtb.serialization`, and for the same reason. Two packages that may not
import each other both need this one path.

- `rtb.reporting.sink` WRITES reports here.
- `rtb.api.routes.reports` SERVES them from here.

`CLAUDE.md` forbids `rtb.api` from loading `rtb.tester`, and
`rtb.reporting` reaches the tester -- so the API cannot import the
package that produces the reports it serves. Duplicating the path
expression on both sides would be the obvious workaround and the wrong
one: the two copies drift, and the failure mode is an API that serves an
empty list while reports pile up in a directory nobody reads. One leaf
both sides import keeps them honest without inverting any dependency.

NOTHING HERE CREATES ANYTHING. It answers "where", and the writer is
the only thing that makes the directory exist -- so a `GET /reports`
before the first report was ever generated sees a missing directory and
reports zero, rather than the API quietly creating an empty tree next to
the operator's data. `read_report_metrics()` does OPEN an existing
sidecar, which is a read and cannot materialise a tree; the invariant
that matters is the creating one, and it is intact.

The metrics sidecar lives here for exactly the reason the filename
parser does: both packages need it and neither may import the other.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

__all__ = [
    "REPORTS_DIRECTORY_NAME",
    "REPORT_STAMP_FORMAT",
    "METRICS_SUFFIX",
    "METRIC_FIELDS",
    "default_reports_root",
    "metrics_path_for",
    "parse_report_stem",
    "read_report_metrics",
]

REPORTS_DIRECTORY_NAME = "reports"


def default_reports_root() -> Path:
    """`backend/var/reports` under the repository root.

    `backend/var/` is already this project's home for generated
    artefacts and is already in `.gitignore`, so reports land beside the
    tester jobs they came from and never enter version control.

    Resolved from this module's own location rather than from the current
    working directory: the three composition roots are launched from
    wherever the operator happens to be standing, and a relative default
    would scatter reports across directories.
    """
    # <repo>/backend/src/rtb/reports_root.py -> <repo>/backend
    return Path(__file__).resolve().parents[2] / "var" / REPORTS_DIRECTORY_NAME


REPORT_STAMP_FORMAT = "%Y%m%d-%H%M%S"
"""How `rtb.reporting.sink.ReportWriter` stamps a report's filename.

A report is named `<stage>-<YYYYmmdd>-<HHMMSS>.html`, optionally with a
`-<n>` collision suffix. That shape is a CONTRACT between the writer and
every reader, which is why it and the parser below live in this leaf
rather than in either side.
"""


METRICS_SUFFIX = ".metrics.json"
"""The sidecar a written report carries its headline metrics in.

`<stem>.metrics.json`, beside `<stem>.html`. It exists because the index
lists reports by SCANNING A DIRECTORY, and the four numbers an operator
sorts on -- profit factor, drawdown, stagnation, trade count -- live
inside each report's embedded payload, several hundred kB down. Reading
every report on every listing would make a page load scale with the
archive; a sidecar is a few dozen bytes and is read in full.

Written by `ReportWriter.emit_backtest()` from the run's own summary,
and by `emit_grid()` from the structure's SELECTED POINT when it has one.

THE SECOND CASE WAS A DEFERRAL DRESSED AS A RULE. This module used to say
a structure writes no sidecar because it "has no single profit factor,
and inventing one by picking a point would be a fabricated number". The
first clause is true; the conclusion skipped a step. A grid does produce
one thing -- the point it selected -- and that point is a real measured
backtest which advances to every later stage. What makes a number
fabricated is standing for something it did not measure, not being one
of many; the row's own stage column says `optimization`, and the index
says once what an optimization row's metrics are.

A structure that selected NOTHING still writes none, and now for the
reason rather than by convention: there is no chosen point for the
numbers to be about.

NOT SERVABLE, and that falls out of the existing gates rather than
needing a new one: `rtb.api.routes.reports` lists and serves `.html`
only, so a sidecar is invisible to every HTTP client. It is read
server-side, by the two scanners, and nowhere else.
"""

METRIC_FIELDS = (
    "profit_factor",
    "return_to_max_drawdown",
    "max_drawdown_percent",
    "max_stagnation_days",
    "trade_count",
)
"""What a sidecar carries, named exactly as `PerformanceSummary` does.

Same spelling on purpose: these values are COPIED from that dataclass and
never recomputed, so a reader tracing a number back finds one definition
rather than two that agree today. `CLAUDE.md` is explicit that hand-
computing any of them is how runs drift.

PRESENCE IS "ANY OF THE FOUR", never one nominated field. A first draft
made `trade_count` the signal, on the reasoning that it is the only one
`PerformanceSummary` types as non-optional -- true of what the WRITER
emits, and irrelevant to what a READER may find. This function drops
corrupt keys individually, so a sidecar whose `trade_count` alone is
unreadable still yields three good numbers; keying presence on that one
field then threw all three away and rendered the row as having no
sidecar at all. The narrower signal contradicted this module's own
one-field-at-a-time rule at the layer above it.
"""


def metrics_path_for(report_path: Path) -> Path:
    """The sidecar beside `report_path`.

    Derived from the report's own path, so the `-<n>` collision suffix
    the writer may have appended is carried along automatically and two
    reports written in the same second cannot share one sidecar.
    """
    return report_path.with_name(f"{report_path.stem}{METRICS_SUFFIX}")


def read_report_metrics(report_path: Path) -> dict[str, float | int] | None:
    """The sidecar's metrics, or `None` when there is nothing readable.

    FAIL-SOFT IN EVERY DIRECTION, and that is the whole design. This is
    decoration on a listing whose real job is to be clickable: a missing,
    truncated, hand-edited or non-JSON sidecar must cost four columns on
    one row, never the listing.

    BOTH `OSError` AND `ValueError` GUARD THE READ, and the second one is
    not belt-and-braces. A first draft caught `OSError` alone, which
    looks exhaustive for a file read and is not:
    `read_text(encoding="utf-8")` raises `UnicodeDecodeError` on invalid
    bytes, and that is a `ValueError`, not an `OSError`. Nothing caught
    it, so it propagated out of `list_reports` and answered the ENTIRE
    `GET /reports` with a 500 -- and `_refresh_index` then swallowed the
    same exception on every later emission, so `index.html` silently
    stopped being rebuilt until the offending file was deleted by hand.
    Reachable without any exotic input: an operator opening a sidecar in
    Notepad and saving it as ANSI with one accented character produces
    exactly those bytes.

    Values are admitted only as real numbers. `bool` is excluded
    explicitly because it is a subclass of `int` in Python, and `True`
    reaching the page as a trade count of `1` is the kind of quiet wrong
    number this project treats as worse than a visible gap. A key whose
    value is anything else is dropped individually rather than voiding
    the whole sidecar -- one corrupt field should not hide three good
    ones.

    A key that is absent, or explicitly `null`, is simply not in the
    returned mapping. The caller renders a missing key as a dash; `None`
    here means "no sidecar", which is the stronger and different claim
    the index uses to drop the columns entirely.

    NON-FINITE VALUES ARE DROPPED, and they are reachable: Python's
    `json` emits and accepts the bare tokens `NaN` and `Infinity`, which
    are not JSON at all but are exactly what a naive round-trip of an
    undefined ratio would produce. The writer refuses to emit one, so a
    sidecar carrying it was written by something else -- and an operator
    reading `Infinity` in a profit-factor column would take it for a
    measurement rather than for the absent value it stands in for.
    """
    try:
        raw = metrics_path_for(report_path).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    try:
        payload = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    metrics: dict[str, float | int] = {}
    for field in METRIC_FIELDS:
        value = payload.get(field)
        if isinstance(value, bool) or not isinstance(value, int | float):
            continue
        if not math.isfinite(value):
            continue
        # A COUNT MUST ARRIVE AS AN INTEGER. Dropped rather than coerced,
        # and this is not pedantry: `rtb.api.models.ReportResponse` types
        # `trade_count` as `int | None`, and Pydantic's lax mode raises on
        # a fractional float -- so a single hand-edited `30.5` would fail
        # the ENTIRE listing rather than one cell. Everything else in this
        # function degrades one field at a time; this keeps that promise
        # true at the one field whose consumer is strict.
        if field == "trade_count" and not isinstance(value, int):
            continue
        metrics[field] = value
    return metrics


def parse_report_stem(stem: str) -> tuple[str | None, str | None]:
    """`(stage, generated_at)` from a report filename stem.

    `in-sample-20260803-120000` -> `("in-sample", "2026-08-03 12:00:00")`.
    Returns `(None, None)` for a stem that does not carry the shape --
    a file copied in by hand, or renamed. Such a file is still listed
    and still servable; what could not be read is reported as unknown
    rather than guessed at.

    SHARED, and that sharing is the point. `rtb.api` may not import
    `rtb.reporting`, so both sides read this filename independently --
    and when they each had their own parser they immediately disagreed:
    one reported the stage of `smoke-20260803-133000` as `smoke`, the
    other as `smoke-20260803`, and the operator saw the second one. One
    function in a leaf both may import removes the failure mode instead
    of documenting it.

    Parsed from the NAME rather than read from the file's mtime,
    deliberately: a report that was copied or restored carries a
    meaningless mtime, and the operator reads this column to tell two
    attempts of the same candidate apart.
    """
    stage, day, clock = _split_stem(stem)
    if stage is None:
        return None, None
    return (
        stage,
        f"{day[:4]}-{day[4:6]}-{day[6:]} {clock[:2]}:{clock[2:4]}:{clock[4:]}",
    )


def _split_stem(stem: str) -> tuple[str | None, str, str]:
    """`(stage, yyyymmdd, hhmmss)`, tolerating the collision suffix.

    THE SUFFIX IS PART OF THE CONTRACT, and a first draft of this parser
    forgot it: `_target()` appends `-2`, `-3`, ... when two emissions
    land in the same wall-clock second, and `in-sample-20260803-120000-2`
    split from the right yields `120000` where the date should be. The
    parser returned "unknown" for exactly the retry-and-rerun cases the
    suffix exists to preserve, so the operator saw two dashes on the one
    file whose provenance they were trying to establish.

    Handled by peeling a trailing all-digit group only when what remains
    still ends in the stamp shape, so a stage that genuinely ends in a
    number is not mistaken for a suffix.
    """
    parts = stem.rsplit("-", 2)
    if len(parts) == 3:
        stage, day, clock = parts
        if stage and _is_stamp(day, clock):
            return stage, day, clock
    # Retry once, peeling a `-<n>` collision suffix.
    head, separator, tail = stem.rpartition("-")
    if separator and tail.isdigit():
        parts = head.rsplit("-", 2)
        if len(parts) == 3:
            stage, day, clock = parts
            if stage and _is_stamp(day, clock):
                return stage, day, clock
    return None, "", ""


def _is_stamp(day: str, clock: str) -> bool:
    return len(day) == 8 and len(clock) == 6 and day.isdigit() and clock.isdigit()
