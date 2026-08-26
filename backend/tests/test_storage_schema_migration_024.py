"""Migration 024 -- `baselines` accepts only the demote transition.

Change `storage-baselines-column-scoped-guard`. The active `baselines`
row decides WHICH backtest an audit recomputes from, and
`compute_audit_hash()` reads `Baseline.backtest_id` from it -- a value
that is not a persisted `audit_results` column, so a repointed baseline
leaves no readable trace in the audit record it changed. Migration 023
froze the deals an audit recomputes; 024 freezes which deals it
recomputes.

Migrations 021-023 all left this table alone because a blanket
append-only rule would refuse `approve()`'s sanctioned
`UPDATE baselines SET approved = 0`. 024 permits exactly that transition
and nothing else.

Two halves carry the weight here, and the second is the harder one:

* the forgery differential -- every forgery runs at version 23 (where it
  must SUCCEED) and at 24 (where it must be refused), so a refusal is
  attributable to the new triggers rather than to a constraint that was
  already there;
* the SANCTIONED-PATH half -- `BaselineRepository.approve()` and
  `create()` are exercised through the real repository, because a guard
  this specific fails by refusing production, not by admitting forgeries.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.schema import SchemaDowngradeError

# Carried forward VERBATIM -- copies, not an import from
# `test_storage_schema_migration_023.py`: an edit that rewrote that file
# must not be able to silently retire the pins it holds.
_PRIOR_GOLDENS: dict[int, str] = {
    1: "cc15877d44f2930ff66fee128a55f5adff130ffdf23a178746fe3ff051e38a5c",
    2: "92f6b9dc7ba2396ecd5d082cd0ce33cc6f1b64cfa3d9d91200132d29cbdb4eaa",
    3: "8bd6c136f56f07d48c76188116c8556cff7671c086211362f8b502dac6f1e932",
    4: "ed142bf1dc7ba34af6b646f8801a2252a1fe7f640a74f0699bb3894153101b89",
    5: "10b5d94b6082a987719f06e542bbc80945e11a1228e853c63450c11eae509eb0",
    6: "a5212cf8aa494325e628c0b93c47a4e5c37661cae33cb9be736b4dd70bd71aa2",
    7: "07b8296533a4ed57a28e5062975914f2d410fd39a32702ffc7e5fa1ba2e1a37f",
    8: "2899807be0c707e0982e02a71234d6d949360277c25a304406e836a20c899fa8",
    9: "2c2b0788774dfc001a77efb0f1826dc8eced141534a5cea91f40a7f394ec5c0c",
    10: "ab15fad7df28653d1af5c633eb83e1aac29d82e75b957c59d07a1cdd123200ea",
    11: "a3037b50cc86dd02984c18b826ffabaeb8115e3e5a7cc7ee71f2e9e275c57746",
    12: "427d7b6d0ffad82ffbaab92d4249c7dcd8b4a79f0305daa9a2725f806384846f",
    13: "126dda6c32d67e2d56069cf39d2460e5585a9e8074731f6be03ffa1fee7d07b9",
    14: "920188dec2b0652d803ab9ff499f9c91f450f6407b8ec9ad84b6799bf063ca8e",
    15: "cf24cb3f26f6cca7a95ee6e551563c55282e7044cb32f9dd73930fa388ef7547",
    16: "e8e5205264b82d10a499f046cec922708464ff99080de6795be6439031f521c3",
    17: "6086b3ce6eee48dd8411f2dd6247614a62bc20fa7692e97ed94271821595bda2",
    18: "b29eaef312a8254e4b6c8111424d9f920398e3a3631208dd65a2bc71813b42ef",
    19: "741096a83fc76000a011b8f1ed2904b5c9cf8282ee5c4c796a8fc8ee3e132698",
    20: "586688968c620bed6116b410013534857b3855269d42d55320ec3e624c4258d3",
    21: "f598e18e122b0288e703d4e742a3af1ae0647f34ea1f9ddd7943eff8501f4350",
    22: "69d7034dedf6d7d94d8ffd9c80516f7440201396fea9bd2257ce6f9533ecf505",
    23: "f9bd97a0ef4090d7d645e902a6fa17636e24f40f5aa881d2c23af85be3a29866",
}

_MIGRATION_024_GOLDEN_SHA256 = (
    "62095db1ff4086462fb2b812356aebafb941cb83e7d94fed724d26dfa85630db"
)

_TRIGGERS = (
    "baselines_no_delete",
    "baselines_update_only_demotes",
    "baselines_no_reinsert_existing",
)

_INSERT_STRATEGY = (
    "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
    "timeframe, created_at_utc) VALUES "
    "(?, 1, ?, 'EURUSD', 'H1', '2024-05-01T00:00:00Z')"
)

_INSERT_BACKTEST = (
    "INSERT INTO backtests (run_hash, strategy_id, strategy_version, "
    "magic_number, symbol, timeframe, ingested_at_utc, total_net_profit, "
    "gross_profit, gross_loss, total_trades) VALUES "
    "(?, ?, 1, ?, 'EURUSD', 'H1', '2024-05-01T00:00:00Z', 10.0, 20.0, "
    "-10.0, 2)"
)

# `id` omitted, exactly as both repository writers omit it.
_INSERT_BASELINE = (
    "INSERT INTO baselines (strategy_id, backtest_id, analytics_json, "
    "approved, created_at_utc) VALUES (?, ?, ?, ?, '2024-05-01T00:00:00Z')"
)


def _raw_connect(path: Path, *, target_version: int) -> sqlite3.Connection:
    """Leaves `recursive_triggers` at SQLite's DEFAULT (OFF) -- the
    configuration of every connection this codebase did not open."""
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn, target_version=target_version)
    assert conn.execute("PRAGMA recursive_triggers").fetchone()[0] == 0
    return conn


def _seed(conn: sqlite3.Connection) -> None:
    """One lineage, two backtests, one ACTIVE baseline pointing at the
    first. The second backtest is what a repointing forgery aims at."""
    conn.execute(_INSERT_STRATEGY, ("strat-a", 4242))
    conn.execute(_INSERT_BACKTEST, ("run-a", "strat-a", 1))
    conn.execute(_INSERT_BACKTEST, ("run-b", "strat-a", 2))
    conn.execute(_INSERT_BASELINE, ("strat-a", 1, '{"net":10.0}', 1))
    conn.commit()


# Each forgery: runs at 23 (must succeed), at 24 (must be refused).
_FORGERIES = (
    # The vector this migration exists for: repoint the active baseline
    # at a different backtest. Every future audit then recomputes from
    # other deals, and the audit hash silently changes with it.
    (
        "repoint_backtest",
        "UPDATE baselines SET backtest_id = 2 WHERE id = 1",
    ),
    (
        "rewrite_analytics",
        "UPDATE baselines SET analytics_json = '{\"net\":999.0}' WHERE id = 1",
    ),
    (
        "move_lineage",
        "UPDATE baselines SET strategy_id = 'strat-z' WHERE id = 1",
    ),
    (
        "backdate",
        "UPDATE baselines SET created_at_utc = '1999-01-01T00:00:00Z' WHERE id = 1",
    ),
    (
        "delete_row",
        "DELETE FROM baselines WHERE id = 1",
    ),
    # Demote and repoint in ONE statement. The demote half is sanctioned;
    # the guard must still refuse, because it requires EVERY other column
    # to be unchanged -- a rule that only checked `approved` would let
    # this through.
    (
        "demote_but_also_repoint",
        "UPDATE baselines SET approved = 0, backtest_id = 2 WHERE id = 1",
    ),
    # Conflicts on the rowid, under a DIFFERENT lineage so the partial
    # unique index is not the rejecter.
    (
        "replace_same_rowid",
        "INSERT OR REPLACE INTO baselines (id, strategy_id, backtest_id, "
        "analytics_json, approved, created_at_utc) VALUES "
        "(1, 'strat-a', 2, '{\"net\":999.0}', 0, '1999-01-01T00:00:00Z')",
    ),
    # Conflicts on the PARTIAL unique index (one active per lineage),
    # with `id` omitted so the rowid is not the conflict target.
    (
        "replace_active_slot",
        "INSERT OR REPLACE INTO baselines (strategy_id, backtest_id, "
        "analytics_json, approved, created_at_utc) VALUES "
        "('strat-a', 2, '{\"net\":999.0}', 1, '1999-01-01T00:00:00Z')",
    ),
)

_SNAPSHOT = (
    "SELECT id, strategy_id, backtest_id, analytics_json, approved, "
    "created_at_utc FROM baselines ORDER BY id"
)


class TestMigration024GoldenHashPin:
    @pytest.mark.parametrize("version", sorted(_PRIOR_GOLDENS))
    def test_prior_migration_scripts_are_byte_identical(self, version: int) -> None:
        text = dict(schema.MIGRATIONS)[version]
        assert hashlib.sha256(text.encode()).hexdigest() == _PRIOR_GOLDENS[version]

    def test_migration_024_script_is_pinned(self) -> None:
        text = dict(schema.MIGRATIONS)[24]
        assert hashlib.sha256(text.encode()).hexdigest() == _MIGRATION_024_GOLDEN_SHA256


class TestMigration024Additivity:
    @pytest.fixture()
    def conn(self, tmp_path: Path):
        connection = db.connect(tmp_path / "rtb.db")
        yield connection
        connection.close()

    def test_migrations_tuple_is_gapless_and_ordered_through_040(self) -> None:
        # A LITERAL, not `latest_version()`. Deriving it would make this
        # assertion agree with whatever the tuple says, which is the one
        # thing it must not do -- adding a migration has to be a decision
        # someone takes, not a number that follows along. Bumped to 25 by
        # `candidate-backtest-provenance`, to 26 by
        # `storage-persist-opening-balance`, to 27 by contextual
        # sensitivity evidence, to 28 by rowid qualification, and to 29
        # by complete guarded-identity derivation.
        assert [version for version, _ in schema.MIGRATIONS] == list(
            range(1, schema.latest_version() + 1)
        )
        # THE TAIL TRIPWIRE MOVED ON, to
        # `test_storage_schema_migration_025.py`, exactly as 023 handed it
        # here. What stays is this file's own claim: 024 is where it was,
        # and nothing reordered the tuple underneath it.
        assert schema.MIGRATIONS[23][0] == 24

    @pytest.mark.parametrize("trigger", _TRIGGERS)
    def test_trigger_exists_on_baselines(
        self, conn: sqlite3.Connection, trigger: str
    ) -> None:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name = ?",
            (trigger,),
        ).fetchone()
        assert row is not None, f"{trigger} missing"
        assert "ON baselines" in row[0]

    def test_ledger_records_024_as_executed(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT script_sha256, source FROM schema_migrations WHERE version = 24"
        ).fetchone()
        assert row == (_MIGRATION_024_GOLDEN_SHA256, "executed")

    def test_attestation_still_verifies(self, conn: sqlite3.Connection) -> None:
        report = verify_migration_attestation(conn)
        assert report.verdict == "verified"
        # AT LEAST 24, not exactly the head. This file's claim is that
        # 024 sits in a verifying ledger; pinning the head duplicated the
        # tail tripwire it had already handed on, and then failed on a
        # database that had simply moved to 026.
        assert report.schema_version >= 24

    def test_downgrade_below_24_is_rejected(self, conn: sqlite3.Connection) -> None:
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=23)


class TestBaselineForgeryDifferential:
    """Each forgery must SUCCEED at 23 and be REFUSED at 24.

    The v23 half is what makes the v24 refusal attributable: without it,
    a refusal could be coming from the partial unique index or a NOT
    NULL constraint that predates this migration.
    """

    @pytest.mark.parametrize(("label", "sql"), _FORGERIES)
    def test_forgery_succeeds_before_the_guards(
        self, tmp_path: Path, label: str, sql: str
    ) -> None:
        conn = _raw_connect(tmp_path / f"v23_{label}.db", target_version=23)
        try:
            _seed(conn)
            conn.execute(sql)
            conn.commit()
        finally:
            conn.close()

    @pytest.mark.parametrize(("label", "sql"), _FORGERIES)
    def test_forgery_is_refused_after_the_guards(
        self, tmp_path: Path, label: str, sql: str
    ) -> None:
        conn = _raw_connect(tmp_path / f"v24_{label}.db", target_version=24)
        try:
            _seed(conn)
            before = conn.execute(_SNAPSHOT).fetchall()
            with pytest.raises(sqlite3.IntegrityError, match="baselines"):
                conn.execute(sql)
            conn.rollback()
            assert conn.execute(_SNAPSHOT).fetchall() == before
        finally:
            conn.close()


class TestTheSanctionedTransitionStillWorks:
    """A guard this specific fails by refusing production, not by
    admitting forgeries. These exercise the REAL repository writers."""

    def test_approve_demotes_then_promotes(self, tmp_path: Path) -> None:
        from rtb.storage.repositories import BaselineRepository

        conn = db.connect(tmp_path / "approve.db")
        try:
            conn.execute(_INSERT_STRATEGY, ("strat-a", 4242))
            conn.execute(_INSERT_BACKTEST, ("run-a", "strat-a", 1))
            conn.execute(_INSERT_BACKTEST, ("run-b", "strat-a", 2))
            conn.commit()
            repo = BaselineRepository(conn)

            first = repo.approve(
                strategy_id="strat-a",
                backtest_id=1,
                analytics_json='{"net":10.0}',
                created_at_utc="2024-05-01T00:00:00Z",
            )
            # The whole point: this demotes `first` via the sanctioned
            # UPDATE and inserts a new active row, all under the guards.
            second = repo.approve(
                strategy_id="strat-a",
                backtest_id=2,
                analytics_json='{"net":20.0}',
                created_at_utc="2024-06-01T00:00:00Z",
            )

            active = repo.get_active("strat-a")
            assert active is not None
            assert active.id == second.id
            assert active.backtest_id == 2
            assert repo.get(first.id).approved is False
        finally:
            conn.close()

    def test_create_inserts_both_approved_and_unapproved(self, tmp_path: Path) -> None:
        from rtb.storage.repositories import BaselineRepository

        conn = db.connect(tmp_path / "create.db")
        try:
            conn.execute(_INSERT_STRATEGY, ("strat-a", 4242))
            conn.execute(_INSERT_BACKTEST, ("run-a", "strat-a", 1))
            conn.execute(_INSERT_BACKTEST, ("run-b", "strat-a", 2))
            conn.commit()
            repo = BaselineRepository(conn)

            inactive = repo.create(
                strategy_id="strat-a",
                backtest_id=1,
                analytics_json='{"net":10.0}',
                created_at_utc="2024-05-01T00:00:00Z",
            )
            assert inactive.approved is False

            active = repo.create(
                strategy_id="strat-a",
                backtest_id=2,
                analytics_json='{"net":20.0}',
                created_at_utc="2024-06-01T00:00:00Z",
                approved=True,
            )
            assert active.approved is True
        finally:
            conn.close()

    def test_a_second_active_row_still_raises_integrity_error(
        self, tmp_path: Path
    ) -> None:
        """The partial unique index kept this invariant before 024; the
        new guard must not change the ERROR CLASS callers catch, only
        which statement reports it first."""
        from rtb.storage.repositories import BaselineRepository

        conn = db.connect(tmp_path / "dupe.db")
        try:
            conn.execute(_INSERT_STRATEGY, ("strat-a", 4242))
            conn.execute(_INSERT_BACKTEST, ("run-a", "strat-a", 1))
            conn.execute(_INSERT_BACKTEST, ("run-b", "strat-a", 2))
            conn.commit()
            repo = BaselineRepository(conn)
            repo.create(
                strategy_id="strat-a",
                backtest_id=1,
                analytics_json='{"net":10.0}',
                created_at_utc="2024-05-01T00:00:00Z",
                approved=True,
            )
            with pytest.raises(sqlite3.IntegrityError):
                repo.create(
                    strategy_id="strat-a",
                    backtest_id=2,
                    analytics_json='{"net":20.0}',
                    created_at_utc="2024-06-01T00:00:00Z",
                    approved=True,
                )
        finally:
            conn.close()

    def test_a_second_lineage_is_unaffected(self, tmp_path: Path) -> None:
        """The active-slot arm keys on `strategy_id`, so another lineage
        may hold its own active baseline at the same time. A guard
        keyed on `approved` alone would refuse this."""
        conn = _raw_connect(tmp_path / "two_lineages.db", target_version=24)
        try:
            _seed(conn)
            conn.execute(_INSERT_STRATEGY, ("strat-b", 5252))
            conn.execute(_INSERT_BACKTEST, ("run-c", "strat-b", 3))
            conn.execute(_INSERT_BASELINE, ("strat-b", 3, '{"net":5.0}', 1))
            conn.commit()
            assert (
                conn.execute(
                    "SELECT COUNT(*) FROM baselines WHERE approved = 1"
                ).fetchone()[0]
                == 2
            )
        finally:
            conn.close()

    def test_a_planted_placeholder_rowid_does_not_block_legitimate_inserts(
        self, tmp_path: Path
    ) -> None:
        """The guard must not become the outage.

        When an INSERT omits the rowid alias, `NEW.id` inside a BEFORE
        INSERT trigger is neither NULL nor the eventual rowid: SQLite
        3.50.4 reports **-1**, a placeholder. A bare `id = NEW.id` arm
        would therefore compare every sanctioned insert against the
        literal -1, so ONE planted row at that rowid -- legal, since
        SQLite permits negative rowids -- would make the guard refuse
        every subsequent legitimate insert forever.

        Reachable by exactly the raw connection this guard exists to
        resist, which is what makes it a denial of service rather than a
        curiosity. `NEW.id > 0` is what prevents it.
        """
        conn = _raw_connect(tmp_path / "planted.db", target_version=24)
        try:
            _seed(conn)
            conn.execute(
                "INSERT INTO baselines (id, strategy_id, backtest_id, "
                "analytics_json, approved, created_at_utc) VALUES "
                "(-1, 'strat-a', 2, '{}', 0, '1999-01-01T00:00:00Z')"
            )
            conn.commit()

            # The whole point: this must still succeed.
            conn.execute(_INSERT_BASELINE, ("strat-a", 2, '{"net":3.0}', 0))
            conn.commit()
            assert conn.execute("SELECT COUNT(*) FROM baselines").fetchone()[0] == 3
        finally:
            conn.close()

    def test_the_placeholder_is_what_this_rests_on(self, tmp_path: Path) -> None:
        """Pins the SQLite behaviour the guard's `NEW.id > 0` depends on.

        Asserted rather than assumed, because two independent reviewers
        reached two different WRONG answers about it -- one said `NEW.id`
        is NULL, the other said it is the about-to-be-assigned rowid. It
        is a negative placeholder. If a future SQLite changes this, the
        guard stays correct (a freshly assigned rowid matches no existing
        row either), but this test tells whoever is reading that the
        reasoning moved.
        """
        conn = _raw_connect(tmp_path / "placeholder.db", target_version=24)
        try:
            conn.execute("CREATE TABLE probe_t (id INTEGER PRIMARY KEY, v TEXT)")
            conn.execute("CREATE TABLE probe_seen (raw)")
            conn.execute(
                "CREATE TRIGGER probe_tr BEFORE INSERT ON probe_t "
                "BEGIN INSERT INTO probe_seen (raw) VALUES (NEW.id); END"
            )
            conn.execute("INSERT INTO probe_t (v) VALUES ('x')")
            observed = conn.execute("SELECT raw FROM probe_seen").fetchone()[0]
            assert observed is not None, (
                "NEW.id was NULL -- the guard's `NEW.id > 0` still holds "
                "(NULL > 0 is NULL, so the arm stays disabled), but the "
                "migration comment's stated mechanism is now wrong"
            )
            assert observed <= 0, (
                f"NEW.id was {observed!r}, a positive value. The guard is "
                "still correct, but for the OTHER reason: a freshly "
                "assigned rowid matches no existing row. Update the "
                "migration comment's reasoning in the module docstring."
            )
        finally:
            conn.close()

    def test_a_null_is_refused_by_the_column_not_the_trigger(
        self, tmp_path: Path
    ) -> None:
        """Pins the division of labour between the trigger and NOT NULL.

        `NOT NULL` constrains STORED values; it says nothing about
        `NEW.*` inside a BEFORE trigger, which runs before constraint
        enforcement. A NULL therefore makes the `WHEN NOT (...)`
        conjunction NULL, `NOT (NULL)` is NULL, and the trigger stays
        SILENT. The write is refused anyway -- by the column. This
        asserts which one speaks, so a future relaxation of a NOT NULL
        surfaces here instead of as a silently widened trigger.
        """
        conn = _raw_connect(tmp_path / "nulls.db", target_version=24)
        try:
            _seed(conn)
            with pytest.raises(sqlite3.IntegrityError, match="NOT NULL constraint"):
                conn.execute(
                    "UPDATE baselines SET approved = 0, analytics_json = NULL "
                    "WHERE id = 1"
                )
            conn.rollback()
            assert conn.execute(_SNAPSHOT).fetchall() == [
                (1, "strat-a", 1, '{"net":10.0}', 1, "2024-05-01T00:00:00Z")
            ]
        finally:
            conn.close()

    @pytest.mark.parametrize(
        ("label", "sql"),
        [
            (
                "text_typed_approved",
                "INSERT OR REPLACE INTO baselines (strategy_id, backtest_id, "
                "analytics_json, approved, created_at_utc) VALUES "
                "('strat-a', 2, '{}', '1', '1999-01-01T00:00:00Z')",
            ),
            (
                "text_typed_rowid",
                "INSERT OR REPLACE INTO baselines (id, strategy_id, backtest_id, "
                "analytics_json, approved, created_at_utc) VALUES "
                "('1', 'strat-a', 2, '{}', 0, '1999-01-01T00:00:00Z')",
            ),
        ],
    )
    def test_type_smuggling_does_not_evade_the_guard(
        self, tmp_path: Path, label: str, sql: str
    ) -> None:
        """A reviewer hypothesised that a TEXT-typed value could make
        `NEW.approved = 1` (or `id = NEW.id`) compare false, skip the
        `WHEN EXISTS` arm, and let the REPLACE destroy the incumbent --
        whose implicit DELETE also bypasses `baselines_no_delete` with
        `recursive_triggers` OFF. Measured: affinity is applied before
        the trigger observes `NEW`, so both are refused. Pinned because
        the hypothesis was plausible and the failure would have been
        silent."""
        conn = _raw_connect(tmp_path / f"smuggle_{label}.db", target_version=24)
        try:
            _seed(conn)
            before = conn.execute(_SNAPSHOT).fetchall()
            with pytest.raises(sqlite3.IntegrityError, match="baselines"):
                conn.execute(sql)
            conn.rollback()
            assert conn.execute(_SNAPSHOT).fetchall() == before
        finally:
            conn.close()

    def test_an_inactive_row_may_be_appended_for_an_active_lineage(
        self, tmp_path: Path
    ) -> None:
        """The active-slot arm tests BOTH sides' `approved`. An
        UNAPPROVED row for a lineage that already has an active one is
        legitimate (`create()` defaults to `approved=False`), and a guard
        that tested only the existing row's `approved` would refuse it."""
        conn = _raw_connect(tmp_path / "append_inactive.db", target_version=24)
        try:
            _seed(conn)
            conn.execute(_INSERT_BASELINE, ("strat-a", 2, '{"net":7.0}', 0))
            conn.commit()
            assert conn.execute("SELECT COUNT(*) FROM baselines").fetchone()[0] == 2
        finally:
            conn.close()
