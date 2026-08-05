"""Recording the opening balance of backtests ingested before 026.

Migration 026 added `backtest_openings` and `ingest_report()` now writes
the pair for everything it stores. Rows ingested BEFORE it have no such
row, and the approved-for-demo page falls back to deriving the LEVEL
arithmetically and stamping it at the first deal's time -- which on this
repository's captured report understates the opening stretch by 1444
minutes and the stagnation figure by a factor of 38.

## Why this is possible at all, against a claim that it was not

The residual was recorded as permanent, on the reasoning that `backtests`
is write-once and re-ingesting a report is an idempotent no-op. Both
halves of that are true and the conclusion does not follow:
`backtest_openings` is a DIFFERENT table with no such row yet, so writing
one is an ordinary insert into a write-once table that has never been
written for that backtest. Nothing was ever in the way.

What was actually needed is the DATA, and it survives: every tester run
leaves its `report.htm` under `backend/var/tester_jobs/<job>/`.

## The match identifies the ROW exactly -- and does NOT identify the FILE

`run_hash()` is a sha256 over the binding plus `report.metrics` plus the
full ordered deal list, and `backtests.run_hash` is UNIQUE, so a hash
names at most one row. Matching is by equality only: never by symbol, by
timeframe, by timestamp or by proximity, and a report whose hash matches
nothing is REPORTED and skipped rather than attached to the nearest row.

WHAT THE HASH DOES NOT COVER IS THE PAIR THIS MODULE WRITES.
`parse_report()` deliberately keeps the leading `type='balance'` row OUT
of `deals`, so `opening_balance` and `opening_balance_at` are outside the
hashed set -- and `run_hash`'s own docstring names the consequence: two
runs identical on binding, metrics and deals are the same identity "even
if some other un-captured input (e.g. the tester's date-range window)
differed". The deposit stamp IS that window's start. So the same EA
re-run from an earlier, trade-free start date produces a DIFFERENT file
with the SAME hash and a DIFFERENT opening.

Not hypothetical: on the operator's own tree, three of six backtests
matched TWO files each. They happened to agree, which is luck rather
than a guarantee -- a first version of this module took whichever file
`sorted()` reached first.

SO A DISAGREEMENT REFUSES. Every matching file is collected, and the
pair is written only when they are UNANIMOUS; otherwise the row is
reported as ambiguous and left alone. That matters more than
convenience: the pair is the START of the balance series every drawdown
and stagnation figure is measured over, so attaching one run's opening
to another's backtest would move numbers a gate already recorded a
verdict against. A row nobody can decide keeps the arithmetic
derivation, which is exactly what it had before.

## What it does not do

It writes nothing else, it never calls `ingest_report()`, and it skips a
backtest that already has an opening rather than replacing it -- the
table is write-once and an attempted overwrite would be refused by
`backtest_openings_one_per_backtest` anyway. A report carrying only half
the pair records nothing, for the same reason ingestion does: a level
without a time cannot seed a balance series.

## It is not atomic across rows, and that is the right trade

`BacktestOpeningRepository.record` owns its own transaction per call, and
this holds no outer one, so a failure partway through leaves a COMMITTED
PREFIX. Re-running recovers completely -- rows that already have an
opening are excluded by the LEFT JOIN, so the second pass picks up
exactly where the first stopped -- and the alternative is worse: one
transaction spanning a walk over hundreds of files holds a write lock for
the whole scan, and a single unreadable file at the end would discard
every correct row before it.

Explicit entry point, never called from `db.connect()` -- the same rule
`rtb.storage.attestation` and `rtb.storage.rowid_audit` follow, and for
the same reason: a maintenance action that mutates evidence is something
an operator decides to run.
"""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from rtb.storage.ingest import StrategyBinding, run_hash
from rtb.storage.repositories import BacktestOpeningRepository
from rtb.tester.report import BacktestReport, ReportParseError, parse_report

__all__ = ["BackfillReport", "backfill_openings", "find_report_files"]


@dataclass(frozen=True, slots=True)
class BackfillReport:
    """What one backfill pass did, in full.

    Every count is separate on purpose. "Nothing happened" has four
    distinguishable causes here -- no report matched, the report carried
    no opening, the row already had one, or there were no rows missing
    one -- and collapsing them into a single number is the "I could not
    look" / "there is nothing there" substitution this codebase refuses.
    """

    recorded: tuple[tuple[int, float, str], ...] = ()
    """`(backtest_id, opening_balance, opening_balance_at_utc)` written."""

    already_recorded: tuple[int, ...] = ()
    missing_after: tuple[int, ...] = ()
    """Backtest ids still without an opening when the pass finished."""

    unparsable: tuple[str, ...] = ()
    """Report paths that could not be read. Named, never counted away."""

    unreadable_directories: tuple[str, ...] = ()
    """Directories the walk could not open, with the error.

    Separate from `unparsable` because they are different failures: a
    file that will not parse is a file this saw, and a directory it could
    not open is a place it never looked. Collapsing them would report the
    second as the first.
    """

    ambiguous: tuple[tuple[int, tuple[str, ...]], ...] = ()
    """`(backtest_id, paths)` where matching reports DISAGREED.

    `run_hash` does not cover the opening pair, so several files can hash
    to one row and carry different deposits. Such a row is refused and
    named -- it keeps the arithmetic derivation, which is what it had
    before this module existed. Writing the first one found would put a
    number nobody chose at the start of the series every drawdown figure
    is measured over.
    """

    matched_without_opening: tuple[int, ...] = ()
    """Rows whose report WAS found and carried no leading balance row."""

    reports_scanned: int = 0
    dry_run: bool = False
    notes: tuple[str, ...] = ()

    @property
    def clean(self) -> bool:
        """Every row that was missing an opening now has one, AND nothing
        was skipped for a reason this pass could not resolve.

        FALSE AFTER A DRY RUN THAT WOULD HAVE WRITTEN SOMETHING, and
        that is the correction rather than pedantry: a first version
        computed `missing_after` by subtracting what it WOULD have
        written, so a dry run that touched nothing reported `clean` and
        an operator scripting on it would conclude the backfill was done.

        A dry run over an ALREADY-COMPLETE database is still `clean`,
        because there the answer is about the database and not about the
        pass -- `recorded` is empty, so there is no pending work for the
        flag to hide.

        `unparsable` COUNTS, and a first version omitted it while the
        clause above already promised otherwise. It is not cosmetic under
        the unanimity rule: a file this could not read might have been a
        SECOND match carrying a different deposit -- precisely the file
        that would have made the row ambiguous and refused an
        irreversible write.
        """
        return not (
            (self.dry_run and self.recorded)
            or self.missing_after
            or self.ambiguous
            or self.unreadable_directories
            or self.unparsable
        )


def find_report_files(root: Path, unreadable: list[str] | None = None) -> list[Path]:
    """Every `report.htm` under `root`, in a stable order, walking with
    `os.scandir` rather than `Path.rglob`.

    NOT rglob, AND A FIRST VERSION'S DOCSTRING CLAIMED THE OPPOSITE OF
    WHAT rglob DOES. It said "`OSError` is deliberately NOT swallowed
    here" while calling the one stdlib helper this project has an
    explicit rule about: `glob`'s recursive walk wraps `scandir()` and
    `entry.is_dir()` in `except OSError: pass`, so an unreadable
    subdirectory contributes zero files SILENTLY. A backfill that reports
    "no report matched" because it could not open a folder is the
    "I could not look" / "there is nothing there" substitution this
    module's own report exists to prevent.

    So the walk is explicit, and every directory it cannot read is
    APPENDED to `unreadable` and surfaced in `BackfillReport`. Sorted, so
    two passes over one tree produce the same notes: a maintenance
    action nobody can re-run and compare is one nobody can check.

    A `root` that is not a readable directory raises, rather than
    returning empty -- a typo'd path must not look like a clean tree.

    Symlinked directories are NOT descended into, which is what
    `Path.rglob` already did (`recurse_symlinks=False` since 3.13) and
    which a first version of this walk lost: following them makes a
    junction loop spin forever and a symlinked sibling double-count.
    """
    collected: list[Path] = []
    pending = [root]
    while pending:
        directory = pending.pop()
        try:
            entries = sorted(os.scandir(directory), key=lambda entry: entry.path)
        except OSError as error:
            if directory == root:
                raise
            if unreadable is not None:
                unreadable.append(f"{directory}: {error}")
            continue
        for entry in entries:
            try:
                # `follow_symlinks=False`, matching what `Path.rglob`
                # already did: since 3.13 it takes `recurse_symlinks=False`
                # by default, so `**` never descends into a symlinked
                # directory. A first version of this walk used the
                # DEFAULT `entry.is_dir()`, which follows -- so a junction
                # loop under the reports root would spin forever with
                # `pending` growing without bound, and a symlinked sibling
                # would yield the same `report.htm` twice. Replacing rglob
                # must not lose a property rglob had.
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                elif entry.name == "report.htm":
                    collected.append(Path(entry.path))
            except OSError as error:  # a vanished or unstattable entry
                if unreadable is not None:
                    unreadable.append(f"{entry.path}: {error}")
    return sorted(collected)


def _report_files(root: Path, unreadable: list[str]) -> list[Path]:
    return find_report_files(root, unreadable)


def _rows_missing_an_opening(
    conn: sqlite3.Connection,
) -> list[tuple[int, StrategyBinding, str]]:
    rows = conn.execute(
        "SELECT b.id, b.run_hash, b.strategy_id, b.strategy_version, b.magic_number, "
        "b.symbol, b.timeframe FROM backtests b "
        "LEFT JOIN backtest_openings o ON o.backtest_id = b.id "
        "WHERE o.id IS NULL ORDER BY b.id"
    ).fetchall()
    return [
        (
            row[0],
            StrategyBinding(
                strategy_id=row[2],
                version=row[3],
                magic_number=row[4],
                symbol=row[5],
                timeframe=row[6],
            ),
            row[1],
        )
        for row in rows
    ]


def backfill_openings(
    conn: sqlite3.Connection, reports_root: Path, *, dry_run: bool = False
) -> BackfillReport:
    """Record the opening pair for every backtest that is missing one.

    `dry_run=True` performs the whole match and writes nothing, so an
    operator can see exactly which rows would gain which values before
    committing to a write into a write-once table.
    """
    missing = _rows_missing_an_opening(conn)
    already = tuple(
        row[0]
        for row in conn.execute(
            "SELECT backtest_id FROM backtest_openings ORDER BY backtest_id"
        )
    )
    if not missing:
        # `dry_run` IS PROPAGATED even here, where nothing would have
        # been written either way. The flag says what MODE the caller
        # asked for, not whether this particular pass happened to write,
        # and a report that answers differently depending on which
        # early-return it took is one nobody can branch on.
        return BackfillReport(
            already_recorded=already,
            dry_run=dry_run,
            notes=("every backtest already carries its opening",),
        )

    wanted = {
        run_hash_value: (backtest_id, binding)
        for backtest_id, binding, run_hash_value in missing
    }

    found: dict[int, list[tuple[Path, float | None, str | None]]] = {}
    unparsable: list[str] = []
    unreadable: list[str] = []
    scanned = 0

    for path in _report_files(reports_root, unreadable):
        scanned += 1
        try:
            report = parse_report(path)
        except (ReportParseError, OSError, ValueError):
            # NAMED, NOT COUNTED AWAY. A report this cannot read might be
            # the one a row is waiting for, and a silent skip would make
            # the pass look complete.
            unparsable.append(str(path))
            continue
        matched = _match(report, wanted)
        if matched is None:
            continue
        _, backtest_id = matched
        stamp = (
            report.opening_balance_at.isoformat()
            if report.opening_balance_at is not None
            else None
        )
        found.setdefault(backtest_id, []).append((path, report.opening_balance, stamp))

    # NO EARLY EXIT ON THE FIRST MATCH, and that is the fix rather than
    # an oversight: stopping there is exactly what made the winner depend
    # on `sorted()` order. Every file is considered, and only a unanimous
    # answer is written.
    recorded: list[tuple[int, float, str]] = []
    without_opening: list[int] = []
    ambiguous: list[tuple[int, tuple[str, ...]]] = []
    openings = BacktestOpeningRepository(conn)

    for backtest_id in sorted(found):
        entries = found[backtest_id]
        pairs = {(level, stamp) for _, level, stamp in entries}
        if len(pairs) > 1:
            ambiguous.append(
                (backtest_id, tuple(sorted(str(path) for path, _, _ in entries)))
            )
            continue
        level, stamp = next(iter(pairs))
        if level is None or stamp is None:
            without_opening.append(backtest_id)
            continue
        if not dry_run:
            openings.record(
                backtest_id=backtest_id,
                opening_balance=level,
                opening_balance_at_utc=stamp,
            )
        recorded.append((backtest_id, level, stamp))

    # WHAT IS STILL MISSING IS A FACT ABOUT THE DATABASE, not about this
    # pass. Under `dry_run` nothing was written, so every row that was
    # missing an opening still is -- a first version subtracted
    # `recorded` unconditionally and reported `clean` for a dry run that
    # had written nothing at all.
    written = {entry[0] for entry in recorded} if not dry_run else set()
    still_missing = tuple(
        backtest_id for backtest_id, _, _ in missing if backtest_id not in written
    )
    return BackfillReport(
        recorded=tuple(recorded),
        already_recorded=already,
        missing_after=still_missing,
        unparsable=tuple(unparsable),
        unreadable_directories=tuple(unreadable),
        ambiguous=tuple(ambiguous),
        matched_without_opening=tuple(without_opening),
        reports_scanned=scanned,
        dry_run=dry_run,
    )


def _match(
    report: BacktestReport, wanted: dict[str, tuple[int, StrategyBinding]]
) -> tuple[str, int] | None:
    """`(run_hash, backtest_id)` for the row this report produced, by
    EXACT hash equality -- or `None`.

    Every candidate binding is tried because `run_hash` covers the
    BINDING as well as the content, so the hash cannot be computed
    without knowing which row is being tested against. There is no
    fallback and no nearest match: a report that hashes to none of them
    returns `None` and is left alone.
    """
    for run_hash_value, (backtest_id, binding) in wanted.items():
        if run_hash(report, binding) == run_hash_value:
            return run_hash_value, backtest_id
    return None
