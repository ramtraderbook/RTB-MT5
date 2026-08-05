"""Backfilling the opening pair onto backtests ingested before 026.

The residual was recorded as PERMANENT, and the reasoning was wrong in a
way worth keeping: `backtests` is write-once and re-ingesting a report is
an idempotent no-op -- both true -- therefore the opening can never be
recorded. It does not follow. `backtest_openings` is a DIFFERENT table
with no row yet for those backtests, so writing one is an ordinary insert
into a write-once table that has never been written. Nothing was in the
way; what was needed was the DATA, and every tester run leaves its
`report.htm` on disk.

Measured on the operator's own database: 694 reports scanned, all six
backtests matched by EXACT run-hash equality, zero unparsable. Two of the
six gained a materially different stagnation figure -- 513.00 -> 532.00
days, and 1.75 -> 209.91, a factor of 120 -- because the derivation
stamps the seed at the first DEAL while the tester recorded the deposit
weeks earlier.

WHAT THESE TESTS ARE ABOUT is that the match is exact and the refusals
are honest. A backfill that guessed which report belongs to which
backtest would attach one run's opening to another's evidence, and the
pair it writes is the START of the series every drawdown and stagnation
figure is measured over.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from rtb.analytics.performance import max_stagnation_days
from rtb.reporting.approval import _balance_points
from rtb.storage import db
from rtb.storage.ingest import StrategyBinding, ingest_report
from rtb.storage.opening_backfill import backfill_openings, find_report_files
from rtb.storage.repositories import BacktestOpeningRepository, StrategyRepository
from rtb.tester.report import parse_report

_REPORT = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "tester_reports"
    / "real_backtest_report.htm"
)


@pytest.fixture()
def conn(tmp_path: Path):
    connection = db.connect(tmp_path / "rtb.db")
    yield connection
    connection.close()


def _jobs_tree(tmp_path: Path, *names: str) -> Path:
    """A `tester_jobs`-shaped tree holding the captured report under each
    given job id -- the layout `backend/var/tester_jobs/<job>/report.htm`
    the real one has."""
    root = tmp_path / "tester_jobs"
    for name in names:
        job = root / name
        job.mkdir(parents=True)
        shutil.copyfile(_REPORT, job / "report.htm")
    return root


def _ingest_without_its_opening(connection: sqlite3.Connection) -> int:
    """A backtest in the state a pre-026 database is in: row and deals
    present, no `backtest_openings` row.

    Built by ingesting normally and then removing the opening, because
    ingestion REQUIRES schema >= 26 (deliberately -- `db.connect()`
    always migrates, so a lower schema is not a state production can be
    in). What is being reproduced is the ROW state, which is real, not
    the schema state, which is not.
    """
    report = parse_report(_REPORT)
    symbol = report.deals[0].symbol
    StrategyRepository(connection).register(
        strategy_id="s",
        version=1,
        magic_number=1,
        symbol=symbol,
        timeframe="D1",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    backtest_id = ingest_report(
        connection,
        report,
        StrategyBinding("s", 1, 1, symbol, "D1"),
        ingested_at_utc="2020-01-01T00:00:00Z",
    ).backtest_id
    connection.execute("DROP TRIGGER backtest_openings_no_delete")
    connection.execute("DELETE FROM backtest_openings")
    connection.execute(
        "CREATE TRIGGER backtest_openings_no_delete BEFORE DELETE ON backtest_openings "
        "BEGIN SELECT RAISE(ABORT, 'backtest_openings is write-once: DELETE forbidden'); END"
    )
    connection.commit()
    return backtest_id


class TestItRecordsWhatWasMissing:
    def test_a_pre_026_row_gains_its_opening(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        backtest_id = _ingest_without_its_opening(conn)
        assert BacktestOpeningRepository(conn).get(backtest_id) is None

        report = backfill_openings(conn, _jobs_tree(tmp_path, "job-a"))

        assert report.clean
        assert report.missing_after == ()
        opening = BacktestOpeningRepository(conn).get(backtest_id)
        assert opening is not None
        parsed = parse_report(_REPORT)
        assert opening.opening_balance == parsed.opening_balance
        assert opening.opening_balance_at_utc == parsed.opening_balance_at.isoformat()

    def test_the_curve_then_starts_at_the_deposit(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """THE WHOLE POINT, end to end. Before the backfill the approval
        page seeds at the first DEAL; after it, at the deposit -- which is
        where the backtest page has always seeded."""
        backtest_id = _ingest_without_its_opening(conn)
        parsed = parse_report(_REPORT)

        before, _, _ = _balance_points(conn, backtest_id)
        assert before[0][0] == parsed.deals[0].time

        backfill_openings(conn, _jobs_tree(tmp_path, "job-a"))

        after, _, _ = _balance_points(conn, backtest_id)
        assert after[0][0] == parsed.opening_balance_at
        assert max_stagnation_days(after) > max_stagnation_days(before)

    def test_a_dry_run_writes_nothing_and_reports_everything(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """A WRITE-ONCE TABLE DESERVES A LOOK FIRST. There is no undo, so
        the operator can see exactly which rows would gain which values
        before committing."""
        backtest_id = _ingest_without_its_opening(conn)

        report = backfill_openings(conn, _jobs_tree(tmp_path, "job-a"), dry_run=True)

        assert [entry[0] for entry in report.recorded] == [backtest_id]
        assert BacktestOpeningRepository(conn).get(backtest_id) is None


class TestTheMatchIsExactAndTheRefusalsAreHonest:
    def test_a_report_that_hashes_to_nothing_is_left_alone(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """NO NEAREST MATCH, EVER. `run_hash` covers the binding, the
        metrics AND the full ordered deal list, so a report that is not
        the one this row produced cannot be mistaken for it -- and
        attaching it anyway would move the start of the series every
        drawdown figure is measured over."""
        backtest_id = _ingest_without_its_opening(conn)
        # Same symbol and timeframe, DIFFERENT content: the shape a
        # proximity match would fall for.
        #
        # UTF-16, and that is not incidental. A first version of this test
        # read the fixture as UTF-8 with `errors="replace"` and wrote it
        # back as UTF-8; the substitution then matched nothing, the file
        # became unparsable, and every assertion below was satisfied by
        # the UNPARSABLE branch instead of the no-match branch it claims
        # to pin. `assert report.unparsable == ()` is what keeps that
        # from happening again.
        root = _jobs_tree(tmp_path, "job-a")
        target = root / "job-a" / "report.htm"
        text = target.read_bytes().decode("utf-16")
        # `Total Net Profit` IS inside the hash. The first attempt at this
        # test moved the deposit's `10 000.00` instead and the file still
        # matched -- which is the very residual this module documents
        # rather than a mistake in the fixture: the deposit row is not
        # hashed. Changing a metric is what actually produces a
        # non-matching report.
        assert ">-5.06<" in text
        target.write_bytes(text.replace(">-5.06<", ">-9.99<", 1).encode("utf-16"))

        report = backfill_openings(conn, root)

        assert report.unparsable == (), "the file must still PARSE, or this proves nothing"
        assert report.reports_scanned == 1
        assert report.recorded == ()
        assert report.missing_after == (backtest_id,)
        assert not report.clean
        assert BacktestOpeningRepository(conn).get(backtest_id) is None

    def test_an_unreadable_report_is_named_not_counted_away(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """A report this cannot read might be the one a row is waiting
        for. Skipping it silently would make the pass look complete."""
        _ingest_without_its_opening(conn)
        root = tmp_path / "tester_jobs"
        (root / "broken").mkdir(parents=True)
        (root / "broken" / "report.htm").write_text("not a report", encoding="utf-8")

        report = backfill_openings(conn, root)

        assert len(report.unparsable) == 1
        assert "broken" in report.unparsable[0]
        assert not report.clean

    def test_a_row_that_already_has_one_is_not_touched(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The table is write-once, so a second write would be REFUSED by
        `backtest_openings_one_per_backtest`. This must not reach that
        refusal at all -- an operator running the backfill twice is a
        normal thing to do."""
        report = parse_report(_REPORT)
        symbol = report.deals[0].symbol
        StrategyRepository(conn).register(
            strategy_id="s",
            version=1,
            magic_number=1,
            symbol=symbol,
            timeframe="D1",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        backtest_id = ingest_report(
            conn,
            report,
            StrategyBinding("s", 1, 1, symbol, "D1"),
            ingested_at_utc="2020-01-01T00:00:00Z",
        ).backtest_id

        outcome = backfill_openings(conn, _jobs_tree(tmp_path, "job-a"))

        assert outcome.recorded == ()
        assert outcome.already_recorded == (backtest_id,)
        assert outcome.clean

    def test_running_it_twice_is_a_no_op(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _ingest_without_its_opening(conn)
        root = _jobs_tree(tmp_path, "job-a")

        first = backfill_openings(conn, root)
        second = backfill_openings(conn, root)

        assert len(first.recorded) == 1
        assert second.recorded == ()
        assert second.clean

    def test_nothing_missing_scans_no_reports_at_all(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """An empty database has nothing to look for, and 825 report
        parses to answer that question would be an absurd way to say so."""
        outcome = backfill_openings(conn, _jobs_tree(tmp_path, "job-a"))
        assert outcome.reports_scanned == 0
        assert outcome.clean
        assert outcome.notes


class TestDisagreeingReportsAreRefusedRatherThanPicked:
    """`run_hash` does NOT cover the pair this module writes.

    `parse_report()` keeps the leading `type='balance'` row out of
    `deals`, so the deposit's level and time are outside the hashed set --
    and `run_hash`'s own docstring names the consequence: two runs
    identical on binding, metrics and deals are one identity "even if
    some other un-captured input (e.g. the tester's date-range window)
    differed". The deposit stamp IS that window's start.

    Measured on the operator's tree: three of six backtests matched TWO
    files each. They agreed, which is luck. A first version wrote
    whichever `sorted()` reached first.
    """

    def test_two_files_agreeing_still_write(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """THE DISCRIMINATION. Refusing every multi-match would refuse the
        operator's real tree, where the duplicates agree -- an outage
        dressed as caution."""
        backtest_id = _ingest_without_its_opening(conn)
        report = backfill_openings(conn, _jobs_tree(tmp_path, "job-a", "job-b"))

        assert report.ambiguous == ()
        assert [entry[0] for entry in report.recorded] == [backtest_id]
        assert report.clean

    def test_two_files_disagreeing_write_nothing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        backtest_id = _ingest_without_its_opening(conn)
        root = _jobs_tree(tmp_path, "job-a", "job-b")
        # Move ONLY the deposit row's timestamp: the deals, the metrics
        # and the binding are untouched, so the hash is unchanged and the
        # two files name the same row with different openings.
        target = root / "job-b" / "report.htm"
        text = target.read_bytes().decode("utf-16")
        moved = text.replace("2024.01.01 00:00:00", "2023.06.01 00:00:00", 1)
        assert moved != text, "the deposit stamp must actually have moved"
        target.write_bytes(moved.encode("utf-16"))

        report = backfill_openings(conn, root)

        assert report.recorded == ()
        assert [entry[0] for entry in report.ambiguous] == [backtest_id]
        assert not report.clean
        # AND THE ROW KEEPS WHAT IT HAD. Refusing leaves the arithmetic
        # derivation in place, which is strictly what it had before this
        # module existed -- never a number nobody chose.
        assert BacktestOpeningRepository(conn).get(backtest_id) is None


class TestTheReportCannotClaimWorkItDidNotDo:
    def test_a_dry_run_is_never_clean(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """`clean` means the database is now complete. A first version
        computed `missing_after` by subtracting what it WOULD have
        written, so a dry run that touched nothing reported `clean` --
        and `CLAUDE.md` tells the operator to dry-run first."""
        _ingest_without_its_opening(conn)
        report = backfill_openings(conn, _jobs_tree(tmp_path, "job-a"), dry_run=True)

        assert report.dry_run is True
        assert not report.clean
        assert report.missing_after != ()

    def test_a_directory_it_could_not_open_is_named(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """`Path.rglob` swallows `scandir`'s OSError, so an unreadable
        folder contributes zero files SILENTLY -- and the affected rows
        would be reported as merely "not found". The walk is explicit for
        that reason.

        A first version of this test made the ROOT return no entries at
        all, so the walk finished after one iteration and the
        `PermissionError` branch never ran: both assertions passed for
        unrelated reasons and deleting the `unreadable.append(...)` line
        would have stayed green. It now asserts the FIELD.
        """
        _ingest_without_its_opening(conn)
        root = _jobs_tree(tmp_path, "job-a")
        real_scandir = os.scandir

        def refuse_the_subdirectory(path):
            if str(path) == str(root):
                return real_scandir(path)
            raise PermissionError("access denied")

        with patch(
            "rtb.storage.opening_backfill.os.scandir",
            side_effect=refuse_the_subdirectory,
        ):
            report = backfill_openings(conn, root)

        assert len(report.unreadable_directories) == 1
        assert "job-a" in report.unreadable_directories[0]
        assert "access denied" in report.unreadable_directories[0]
        assert report.reports_scanned == 0
        assert not report.clean

    def test_an_unparsable_file_alone_is_enough_to_deny_clean(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Under the unanimity rule a file this could not read might have
        been the SECOND match carrying a different deposit -- the one that
        would have made the row ambiguous and refused the write. So it
        counts even when every row was written."""
        _ingest_without_its_opening(conn)
        root = _jobs_tree(tmp_path, "job-a")
        (root / "broken").mkdir()
        (root / "broken" / "report.htm").write_text("not a report", encoding="utf-8")

        report = backfill_openings(conn, root)

        assert report.missing_after == ()  # every row WAS written
        assert len(report.unparsable) == 1
        assert not report.clean

    def test_a_symlinked_directory_is_not_descended_into(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """`Path.rglob` takes `recurse_symlinks=False`, and the explicit
        walk that replaced it must not lose that: following symlinks makes
        a junction loop spin forever and a symlinked sibling yield the
        same report twice."""
        root = _jobs_tree(tmp_path, "job-a")
        try:
            os.symlink(root / "job-a", root / "mirror", target_is_directory=True)
        except OSError:  # pragma: no cover - needs privilege on Windows
            pytest.skip("this host does not permit creating a directory symlink")

        assert len(find_report_files(root)) == 1

    def test_a_root_that_cannot_be_opened_raises(self, tmp_path: Path) -> None:
        """A TYPO MUST NOT LOOK LIKE A CLEAN TREE. Everything below the
        root is reported; the root itself raises, because there is no
        result to report on."""
        with pytest.raises(OSError):
            find_report_files(tmp_path / "no-such-directory")
