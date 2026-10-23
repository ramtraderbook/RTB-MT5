"""The `robustness` subcommand, driven through `main()`.

`test_reporting_recall.py` exercises the library functions against an
in-memory connection. That leaves the composition root untested -- and
the root is where this feature's safety lives:

- `_read_only_connection()`, which its own docstring calls "the single
  most important line in the subcommand", because the alternative
  (`rtb.storage.db.connect()`) MIGRATES and would create a phantom empty
  database behind a typo'd `--db`;
- the per-stage split between "this candidate never reached that stage"
  (ordinary, skip, exit 0) and "this row contradicts itself" (the failure
  the feature exists to surface, exit 4);
- the `emit` dict wiring, where a missing key is an unbound method the
  library tests cannot see.

This repository has already been bitten by exactly that gap: a TypeError
at an untested call site, swallowed by a correct `except`, which killed a
working report while both halves stayed green.

Every test here uses an ON-DISK database, because `mode=ro` and the
0-byte and foreign-file refusals are meaningless against `:memory:`.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from rtb.campaign.pipeline import generate_candidate
from rtb.reporting.__main__ import main
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository
from tests.recall_fixtures import (
    _USAGE,
    _candidate_row_id,
    _insert_sensitivity,
    _insert_walk_forward,
    _seed_campaign,
    _seed_out_of_sample,
)


def _campaign_database(path: Path, **kwargs) -> sqlite3.Connection:
    conn = db.connect(path)
    _seed_campaign(conn, **kwargs)
    return conn


@pytest.fixture
def campaign_db(tmp_path: Path) -> Path:
    path = tmp_path / "campaign.db"
    conn = _campaign_database(path)
    _insert_walk_forward(conn, nets=[42.1, -20.0, 60.0])
    conn.close()
    return path


def _run(*argv: str) -> int:
    return main(["robustness", *argv])


class TestTheDatabaseIsOpenedReadOnlyOrNotAtAll:
    def test_a_path_that_does_not_exist_creates_nothing(self, tmp_path: Path):
        """THE ONE THAT MATTERS. `rtb.storage.db.connect()` MIGRATES:
        handed a missing path it creates a database, runs every
        migration, and returns a connection to a brand-new empty one --
        so a typo'd `--db` would leave a phantom on disk and the command
        would then report, correctly and uselessly, that it holds no such
        candidate."""
        missing = tmp_path / "typo.db"
        assert _run("--db", str(missing), "--candidate-id", "cand-recall") == 3
        assert not missing.exists()
        assert list(tmp_path.iterdir()) == []

    def test_a_zero_byte_file_is_refused_by_the_size_guard(
        self, tmp_path: Path, capsys
    ):
        """SQLite accepts an empty file as a valid EMPTY database.

        THE MESSAGE IS ASSERTED, not only the exit code. All three
        refusal paths return 3, so `== 3` alone cannot tell which guard
        fired -- delete the size check and this test still passed,
        because the `candidates`-table check refuses the same file with a
        different sentence. A test that cannot see which guard it is
        about is not pinning that guard.
        """
        empty = tmp_path / "empty.db"
        empty.touch()
        assert _run("--db", str(empty), "--candidate-id", "cand-recall") == 3
        assert "0-byte file" in capsys.readouterr().err

    def test_a_file_that_is_not_a_database_is_refused_by_message(
        self, tmp_path: Path, capsys
    ):
        """`sqlite3.connect()` does not read the file's header -- it
        opens lazily -- so `--db pipeline.json` connected happily and
        then raised `file is not a database` from the first SELECT,
        several frames past this command's own error handling, as an
        uncaught traceback."""
        notadb = tmp_path / "pipeline.json"
        notadb.write_text('{"walk_forward": {}}', encoding="utf-8")
        assert _run("--db", str(notadb), "--candidate-id", "cand-recall") == 3
        assert "could not be read as a SQLite database" in capsys.readouterr().err

    def test_a_foreign_sqlite_database_is_refused(self, tmp_path: Path, capsys):
        """A real SQLite file from another project opens fine and has no
        `candidates`, which would surface as `no such table` rather than
        as a statement about the wrong file being supplied."""
        foreign = tmp_path / "other.db"
        conn = sqlite3.connect(foreign)
        conn.execute("CREATE TABLE unrelated (x INTEGER)")
        conn.commit()
        conn.close()
        assert _run("--db", str(foreign), "--candidate-id", "cand-recall") == 3
        assert "no 'candidates' table" in capsys.readouterr().err

    def test_a_directory_is_refused(self, tmp_path: Path):
        assert _run("--db", str(tmp_path), "--candidate-id", "cand-recall") == 3

    def test_the_connection_it_opens_cannot_write(self, campaign_db: Path):
        """SQLITE REFUSES THE WRITE, which is the actual guarantee.

        An earlier version compared `read_bytes()` of the main file
        before and after the run. That is weaker than its own name: every
        database this reads is WAL-mode, so a write could land in a
        `-wal` sidecar and leave the main file byte-identical. Asserting
        that the URI this command builds cannot accept an UPDATE tests
        the property directly.
        """
        from rtb.reporting.__main__ import _read_only_connection

        conn = _read_only_connection(campaign_db)
        try:
            with pytest.raises(sqlite3.OperationalError, match="readonly"):
                conn.execute("UPDATE candidates SET state = 'IDEA'")
        finally:
            conn.close()

    def test_a_run_leaves_the_database_file_unchanged(self, campaign_db: Path):
        """Weaker than the test above and kept as a companion to it: it
        cannot see a `-wal` sidecar. It still catches a whole-file
        rewrite."""
        before = campaign_db.read_bytes()
        assert _run(
            "--db", str(campaign_db), "--candidate-id", "cand-recall",
            "--reports-root", str(campaign_db.parent / "reports"),
        ) == 0
        assert campaign_db.read_bytes() == before

    def test_it_leaves_an_empty_wal_beside_a_cleanly_closed_database(
        self, campaign_db: Path
    ):
        """THE DISCLOSED CAVEAT, PINNED AS THE MEASUREMENT IT IS.

        The module docstring says a read of a cleanly-closed WAL database
        CREATES a 0-byte `-wal` and a scratch `-shm` that outlive the
        connection. Asserted unconditionally, in both directions: they
        exist, and the `-wal` is empty.

        AN EARLIER VERSION OF THIS TEST WAS WORTHLESS, and the way it
        failed is worth keeping. It asserted the size only `if
        wal.exists()`, with a docstring saying that a non-empty `-wal`
        would be the signal if this path ever started writing. Measured:
        a read-WRITE connection that writes and closes cleanly
        CHECKPOINTS and UNLINKS the `-wal`, so under exactly that
        regression `wal.exists()` is False, the assertion is skipped, and
        the test passes green.

        The write regression is caught by the two tests around this one
        -- SQLite refusing the UPDATE, and the main file's bytes being
        unchanged (a checkpointed write lands there). This one pins the
        caveat's own claim and nothing more, which is all it was ever
        able to do.
        """
        assert _run(
            "--db", str(campaign_db), "--candidate-id", "cand-recall",
            "--reports-root", str(campaign_db.parent / "reports"),
        ) == 0
        wal = campaign_db.with_name(campaign_db.name + "-wal")
        shm = campaign_db.with_name(campaign_db.name + "-shm")
        assert wal.exists(), "the docstring claims a -wal is created; it was not"
        assert shm.exists(), "the docstring claims a -shm is created; it was not"
        assert wal.stat().st_size == 0, "the read-only path put bytes in the WAL"

    def test_a_read_creates_nothing_when_a_campaign_is_already_running(
        self, campaign_db: Path
    ):
        """The other half of the same paragraph: when a writer already
        holds the database the sidecars exist, so the read adds nothing.

        This is the case an operator actually hits -- reading a campaign
        mid-drive -- and the caveat is about the OTHER one.
        """
        writer = db.connect(campaign_db)
        try:
            before = sorted(p.name for p in campaign_db.parent.iterdir())
            assert _run(
                "--db", str(campaign_db), "--candidate-id", "cand-recall",
                "--reports-root", str(campaign_db.parent / "reports-live"),
            ) == 0
            after = sorted(p.name for p in campaign_db.parent.iterdir())
            created = set(after) - set(before)
            assert created <= {"reports-live"}, f"the read created {created}"
        finally:
            writer.close()

    def test_immutable_would_be_the_only_way_to_avoid_them_and_it_lies(
        self, tmp_path: Path
    ):
        """WHY THE CAVEAT IS NOT A TODO.

        `immutable=1` is the one switch that suppresses the sidecars. It
        tells SQLite the file cannot change and disables locking and
        change detection -- so against a live writer it silently returns
        STALE ROWS. For this command that would mean rendering a page
        from rows that omit the most recent verdict a gate recorded,
        which is far worse than a scratch file.

        Its own scratch database, deliberately: the property under test
        is SQLite's, not this campaign schema's, and a real campaign
        locks against new candidates once its OOS row exists.

        Pinned because `immutable=1` is exactly what a future reader
        would 'close' the caveat with.
        """
        path = tmp_path / "wal.db"
        writer = sqlite3.connect(path)
        writer.execute("PRAGMA journal_mode = WAL")
        writer.execute("CREATE TABLE t (x TEXT)")
        writer.execute("INSERT INTO t VALUES ('before')")
        writer.commit()
        # CHECKPOINTED, so the schema and the first row live in the main
        # file. Without this `immutable=1` cannot even see the table --
        # a louder version of the same lie, but it would make the
        # assertion below about a missing TABLE rather than about a
        # missing committed ROW, which is the case that matters here.
        writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")

        uri = path.resolve().as_uri()
        stale = sqlite3.connect(f"{uri}?mode=ro&immutable=1", uri=True)
        honest = sqlite3.connect(f"{uri}?mode=ro", uri=True)
        try:
            writer.execute("INSERT INTO t VALUES ('committed-after-open')")
            writer.commit()
            rows = "SELECT count(*) FROM t"
            assert honest.execute(rows).fetchone()[0] == 2
            # THE LIE. Same file, same instant, one committed row missing.
            assert stale.execute(rows).fetchone()[0] == 1
        finally:
            stale.close()
            honest.close()
            writer.close()


class TestTheStagesAreWrittenAndTheAbsencesNamed:
    def test_it_writes_the_page_for_the_stage_that_has_a_row(
        self, campaign_db: Path, capsys
    ):
        root = campaign_db.parent / "reports"
        assert _run(
            "--db", str(campaign_db), "--candidate-id", "cand-recall",
            "--reports-root", str(root),
        ) == 0
        pages = sorted(p.name for p in (root / "cand-recall").glob("*.html"))
        assert len(pages) == 1
        assert pages[0].startswith("walk-forward-")

    def test_a_stage_with_no_row_is_named_and_skipped_not_failed(
        self, campaign_db: Path, capsys
    ):
        """`--stage all` on a candidate rejected at walk-forward should
        still write the page it does have. The absence is ORDINARY."""
        root = campaign_db.parent / "reports"
        code = _run(
            "--db", str(campaign_db), "--candidate-id", "cand-recall",
            "--reports-root", str(root),
        )
        assert code == 0
        errors = capsys.readouterr().err
        assert "sensitivity: candidate" in errors
        assert "monte-carlo: candidate" in errors
        assert "REFUSED" not in errors

    def test_a_candidate_with_no_rows_at_all_exits_input(self, tmp_path: Path):
        """The second candidate is created BEFORE any walk-forward row,
        because seeding one writes the `oos_results` row that LOCKS the
        campaign: `generate_candidate` then refuses with "OOS is locked
        ... no new candidates may be generated, regardless of pass/fail".
        Ordering the fixture around that is not a workaround -- it is the
        campaign contract this whole pipeline rests on."""
        path = tmp_path / "campaign.db"
        conn = _campaign_database(path)
        generate_candidate(
            conn,
            campaign=CampaignRepository(conn).get("camp-recall"),
            usage=_USAGE,
            candidate_id="cand-bare",
            params_json='{"period": 14}',
            generation=1,
            parameter_count=1,
            complexity_score=1.0,
            created_at_utc="2020-01-02T00:00:00Z",
        )
        conn.commit()
        _insert_walk_forward(conn, nets=[42.1, -20.0, 60.0])
        conn.close()
        assert _run(
            "--db", str(path), "--candidate-id", "cand-bare",
            "--reports-root", str(tmp_path / "reports"),
        ) == 3

    def test_an_unknown_candidate_exits_input(self, campaign_db: Path):
        assert _run(
            "--db", str(campaign_db), "--candidate-id", "cand-nope",
            "--reports-root", str(campaign_db.parent / "reports"),
        ) == 3

    def test_one_named_stage_writes_only_that_page(self, campaign_db: Path):
        root = campaign_db.parent / "reports"
        assert _run(
            "--db", str(campaign_db), "--candidate-id", "cand-recall",
            "--stage", "walk-forward", "--reports-root", str(root),
        ) == 0
        assert len(list((root / "cand-recall").glob("*.html"))) == 1

    def test_re_running_writes_a_second_page_rather_than_corrupting_the_first(
        self, campaign_db: Path
    ):
        root = campaign_db.parent / "reports"
        for _ in range(2):
            assert _run(
                "--db", str(campaign_db), "--candidate-id", "cand-recall",
                "--stage", "walk-forward", "--reports-root", str(root),
            ) == 0
        pages = list((root / "cand-recall").glob("walk-forward-*.html"))
        assert len(pages) == 2
        assert all(page.read_text(encoding="utf-8").strip() for page in pages)


class TestARefusalIsNotAnAbsence:
    def test_a_row_that_contradicts_its_verdict_exits_refused(self, tmp_path: Path):
        """THE DISTINCTION THE EXIT CODE EXISTS FOR. A contradicted row
        used to exit 0 whenever some other stage happened to render, so a
        script could not tell "never reached that stage" from "this row
        disagrees with what the gate recorded"."""
        path = tmp_path / "campaign.db"
        conn = _campaign_database(path)
        _insert_walk_forward(conn, nets=[42.1, -20.0, 60.0], passed=False)
        conn.close()
        assert _run(
            "--db", str(path), "--candidate-id", "cand-recall",
            "--reports-root", str(tmp_path / "reports"),
        ) == 4

    def test_a_refusal_still_lets_the_other_stages_write(self, tmp_path: Path, capsys):
        """A refused stage must not cost the pages that are sound -- but
        the exit code still reports the refusal."""
        path = tmp_path / "campaign.db"
        conn = _campaign_database(path)
        _insert_walk_forward(conn, nets=[42.1, -20.0, 60.0])
        _insert_sensitivity(
            conn, baseline=155.3, neighbours=[140.0, 150.0], passed=False
        )
        conn.close()
        root = tmp_path / "reports"
        code = _run(
            "--db", str(path), "--candidate-id", "cand-recall",
            "--reports-root", str(root),
        )
        assert code == 4
        assert "REFUSED" in capsys.readouterr().err
        written = sorted(p.name.split("-2026")[0] for p in (root / "cand-recall").glob("*.html"))
        assert written == ["walk-forward"]

    def test_a_malformed_row_refuses_that_stage_rather_than_the_run(
        self, tmp_path: Path, capsys
    ):
        """`FoldResult(**metric)` raises a bare `TypeError` and
        `build_walk_forward_result` raises `FoldWindowError`; neither is
        a `RecallError`, so both used to abort the whole run with a
        traceback and write NOTHING -- including for the stages that
        would have rendered."""
        path = tmp_path / "campaign.db"
        conn = _campaign_database(path)
        # INSERTED, never UPDATEd: `walk_forward_results` is write-once
        # and refuses UPDATE outright, which is the guarantee that makes
        # a recorded verdict worth reading back at all.
        _seed_out_of_sample(conn)
        conn.execute(
            "INSERT INTO walk_forward_results (candidate_id, fold_windows_json, "
            "fold_metrics_json, profitable_fold_fraction, max_fold_profit_share, passed, "
            "provenance_json, provenance_sha256, recorded_at_utc) "
            "VALUES (?, '[]', ?, 1.0, 0.4, 1, ?, ?, '2026-08-04T00:00:00Z')",
            (
                _candidate_row_id(conn),
                json.dumps([{"index": 1, "unexpected": True}]),
                '{"test":"walk-forward"}',
                "a1d9bcf08edf4a76518f228b987fe8ad0893a064e70ae372acecb8d053779575",
            ),
        )
        conn.commit()
        conn.close()
        code = _run(
            "--db", str(path), "--candidate-id", "cand-recall",
            "--reports-root", str(tmp_path / "reports"),
        )
        assert code == 4
        assert "could not be read back" in capsys.readouterr().err


class TestTheIdentityComesFromTheDatabase:
    def test_symbol_and_period_are_read_rather_than_left_blank(self, tmp_path: Path):
        """They live on the candidate's `strategies` row, reached through
        `lineage_strategy_id` -- NOT on `Candidate`, where an earlier
        draft read them with a `getattr` default and got None every time.

        The driver-emitted page for the same candidate carries them, so
        dashes here would put two rows in one index disagreeing about
        what they are about -- and a `getattr` default makes that silent,
        which is the same shape as a lookup that cannot fail and so
        cannot be seen to have failed.
        """
        from rtb.reporting.recall import recall_walk_forward
        from rtb.storage.repositories import StrategyRepository

        path = tmp_path / "campaign.db"
        conn = db.connect(path)
        StrategyRepository(conn).register(
            strategy_id="strat-recall",
            version=1,
            magic_number=990001,
            symbol="EURUSD",
            timeframe="M15",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        _seed_campaign(conn, lineage_strategy_id="strat-recall")
        _insert_walk_forward(conn, nets=[42.1, -20.0, 60.0])
        conn.close()

        readonly = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            view = recall_walk_forward(readonly, "cand-recall")
        finally:
            readonly.close()
        assert view.identity.symbol == "EURUSD"
        assert view.identity.period == "M15"

    def test_a_candidate_with_no_strategy_row_renders_dashes_not_a_guess(
        self, campaign_db: Path
    ):
        """The fixture campaign has no `strategies` row, so the pair is
        genuinely unavailable. `RunIdentity` renders an absent field as a
        dash, which its own docstring is explicit is better than a
        plausible invention on a report a strategy is judged by."""
        from rtb.reporting.recall import recall_walk_forward

        readonly = sqlite3.connect(
            f"{campaign_db.resolve().as_uri()}?mode=ro", uri=True
        )
        try:
            view = recall_walk_forward(readonly, "cand-recall")
        finally:
            readonly.close()
        assert view.identity.symbol is None
        assert view.identity.period is None


class TestADeclaredRiskPolicyThroughThePublicCommand:
    """`python -m rtb.reporting robustness --stage monte-carlo` on rows the
    REAL gate persisted under a declared policy (T2a regression)."""

    @staticmethod
    def _gate_database(path: Path, candidate_id: str, **changes) -> str:
        from tests import test_montecarlo_gate as gate

        conn = db.connect(path)
        updated, _, _ = gate.TestDeclaredRiskPolicyGate()._evaluate(
            conn, gate._policy_config(**changes), candidate_id=candidate_id
        )
        conn.close()
        return updated.state

    @staticmethod
    def _digest(path: Path) -> str:
        import hashlib

        return hashlib.sha256(path.read_bytes()).hexdigest()

    def _recall(self, path: Path, candidate_id: str, root: Path) -> int:
        return _run(
            "--db", str(path), "--candidate-id", candidate_id, "--stage", "monte-carlo",
            "--reports-root", str(root),
        )

    @staticmethod
    def _page_criteria(root: Path, candidate_id: str) -> dict[str, dict]:
        import re

        (page,) = (root / candidate_id).glob("monte-carlo-*.html")
        match = re.search(
            r'<script id="report-data" type="application/json">(.*?)</script>',
            page.read_text(encoding="utf-8"), re.S,
        )
        assert match is not None
        return {row["key"]: row for row in json.loads(match.group(1))["criteria"]}

    def test_a_policy_pass_renders_its_policy_rows_and_exits_clean(self, tmp_path: Path):
        path = tmp_path / "gate.db"
        assert self._gate_database(path, "cand-pass") == "MONTE_CARLO_PASSED"
        before = self._digest(path)
        root = tmp_path / "reports"
        assert self._recall(path, "cand-pass", root) == 0
        rows = self._page_criteria(root, "cand-pass")
        assert rows["mc_c_policy_drawdown"]["passed"] is True
        assert rows["mc_c_policy_profit_p10"]["threshold"] == pytest.approx(-1500.0)
        assert rows["mc_c_real_vs_p90"]["threshold"] is None
        assert self._digest(path) == before

    def test_a_policy_rejection_renders_the_failing_policy_rows(self, tmp_path: Path):
        path = tmp_path / "gate.db"
        state = self._gate_database(
            path, "cand-reject", max_drawdown_pct=0.5, min_profit_p10_pct=50.0
        )
        assert state == "CANDIDATE_REJECTED"
        before = self._digest(path)
        root = tmp_path / "reports"
        assert self._recall(path, "cand-reject", root) == 0
        rows = self._page_criteria(root, "cand-reject")
        assert rows["mc_c_policy_drawdown"]["passed"] is False
        assert rows["mc_c_policy_profit_p10"]["passed"] is False
        assert "mc_c_policy_ruin_frequency" not in rows
        assert self._digest(path) == before

    def test_a_corrupt_pinned_policy_is_refused_without_writing(self, tmp_path: Path, capsys):
        from tests.recall_fixtures import _MONTE_CARLO_CONFIG, _insert_monte_carlo

        path = tmp_path / "campaign.db"
        conn = _campaign_database(
            path, monte_carlo={**_MONTE_CARLO_CONFIG, "risk_policy": {"version": 2}}
        )
        _insert_monte_carlo(conn, real_drawdown=150.0)
        conn.close()
        before = self._digest(path)
        root = tmp_path / "reports"
        assert self._recall(path, "cand-recall", root) == 4
        assert "could not be read back" in capsys.readouterr().err
        assert not list(root.glob("*/monte-carlo-*.html"))
        assert self._digest(path) == before
