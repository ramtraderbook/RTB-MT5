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

Nothing here reads the filesystem or creates a directory. It answers
"where", and the writer is the only thing that makes the directory
exist -- so a `GET /reports` before the first report was ever generated
sees a missing directory and reports zero, rather than the API quietly
creating an empty tree next to the operator's data.
"""

from __future__ import annotations

from pathlib import Path

__all__ = [
    "REPORTS_DIRECTORY_NAME",
    "REPORT_STAMP_FORMAT",
    "default_reports_root",
    "parse_report_stem",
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
