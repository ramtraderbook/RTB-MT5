"""Tests for `rtb.storage.campaigns.CampaignTickDatasetRepository`
(migration 020, SDD change `campaign-tick-data-pinning`) --
the repository-layer write-once-by-verification behavior on top of the
schema-layer guards `test_storage_schema_migration_020.py` already
covers.

Mirrors `test_storage_schema_migration_013.py::TestPutOnceRepository`/
`TestPutOnceIntegrityErrorRace`'s structure exactly, adapted to the
`(campaign_id, symbol)` keying and the two comparison fields
(`snapshot_json`, `snapshot_sha256`)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from rtb.campaign.errors import TickDatasetMismatchError
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository, CampaignTickDatasetRepository
from rtb.tester.tickdata import (
    canonical_tick_dataset_json,
    snapshot_tick_dataset,
    tick_dataset_sha256,
)

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_tick_020"):
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )


class TestPutOnceRepository:
    def test_first_call_inserts(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_tick_insert")
        repo = CampaignTickDatasetRepository(conn)

        record = repo.put_once(
            campaign.id,
            symbol="EURUSD",
            snapshot_json='{"symbol":"EURUSD"}',
            snapshot_sha256="a" * 64,
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

        assert record.campaign_id == campaign.id
        # NOT "EURUSD": `put_once()` casefolds `symbol` structurally
        # (Judgment Day round 2 FIX D), so the persisted identity is
        # ALWAYS casefolded regardless of the case the caller supplied.
        assert record.symbol == "eurusd"
        assert record.snapshot_json == '{"symbol":"EURUSD"}'
        fetched = repo.get(campaign.id, "EURUSD")
        assert fetched == record

    def test_second_call_with_identical_snapshot_is_a_no_op_verify(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_tick_verify")
        repo = CampaignTickDatasetRepository(conn)
        first = repo.put_once(
            campaign.id,
            symbol="EURUSD",
            snapshot_json='{"symbol":"EURUSD"}',
            snapshot_sha256="a" * 64,
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

        second = repo.put_once(
            campaign.id,
            symbol="EURUSD",
            snapshot_json='{"symbol":"EURUSD"}',
            snapshot_sha256="a" * 64,
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

        assert second == first
        # `"eurusd"`, NOT `"EURUSD"`: this is a raw SQL query, not
        # `CampaignTickDatasetRepository.get()`, so it is NOT casefolded
        # automatically -- `put_once()` persists the casefolded identity
        # (Judgment Day round 2 FIX D), so the row genuinely lives under
        # `"eurusd"` regardless of the case supplied to `put_once()`.
        row = conn.execute(
            "SELECT COUNT(*) FROM campaign_tick_datasets WHERE campaign_id = ? AND symbol = ?",
            (campaign.id, "eurusd"),
        ).fetchone()
        assert row[0] == 1

    def test_second_call_with_differing_snapshot_raises_mismatch_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_tick_mismatch")
        repo = CampaignTickDatasetRepository(conn)
        repo.put_once(
            campaign.id,
            symbol="EURUSD",
            snapshot_json='{"symbol":"EURUSD"}',
            snapshot_sha256="a" * 64,
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

        with pytest.raises(TickDatasetMismatchError):
            repo.put_once(
                campaign.id,
                symbol="EURUSD",
                snapshot_json='{"symbol":"EURUSD","moved":true}',  # DIFFERS
                snapshot_sha256="b" * 64,
                recorded_at_utc="2020-01-02T00:00:00Z",
            )

        reloaded = repo.get(campaign.id, "EURUSD")
        assert reloaded.snapshot_json == '{"symbol":"EURUSD"}'
        assert reloaded.snapshot_sha256 == "a" * 64

    def test_second_call_with_differing_sha256_only_raises_mismatch(
        self, conn: sqlite3.Connection
    ) -> None:
        """`_mismatched_fields()` reports EITHER field disagreeing, not
        just `snapshot_json` -- the hash is checked too, never treated
        as redundant with the canonical bytes."""
        campaign = _make_campaign(conn, campaign_id="camp_tick_hash_mismatch")
        repo = CampaignTickDatasetRepository(conn)
        repo.put_once(
            campaign.id,
            symbol="EURUSD",
            snapshot_json='{"symbol":"EURUSD"}',
            snapshot_sha256="a" * 64,
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

        with pytest.raises(TickDatasetMismatchError):
            repo.put_once(
                campaign.id,
                symbol="EURUSD",
                snapshot_json='{"symbol":"EURUSD"}',  # SAME bytes
                snapshot_sha256="c" * 64,  # but a DIFFERENT hash
                recorded_at_utc="2020-01-02T00:00:00Z",
            )

        reloaded = repo.get(campaign.id, "EURUSD")
        assert reloaded.snapshot_sha256 == "a" * 64

    def test_per_symbol_independence_within_one_campaign(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_tick_multi_symbol")
        repo = CampaignTickDatasetRepository(conn)

        eurusd = repo.put_once(
            campaign.id,
            symbol="EURUSD",
            snapshot_json='{"symbol":"EURUSD"}',
            snapshot_sha256="a" * 64,
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        gbpusd = repo.put_once(
            campaign.id,
            symbol="GBPUSD",
            snapshot_json='{"symbol":"GBPUSD"}',
            snapshot_sha256="b" * 64,
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

        assert eurusd.id != gbpusd.id
        assert repo.get(campaign.id, "EURUSD") == eurusd
        assert repo.get(campaign.id, "GBPUSD") == gbpusd

    def test_get_returns_none_when_unseeded(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_tick_unseeded")
        assert CampaignTickDatasetRepository(conn).get(campaign.id, "EURUSD") is None

    def test_get_finds_row_pinned_with_a_differently_cased_symbol(
        self, conn: sqlite3.Connection
    ) -> None:
        """Judgment Day round 2 FIX D: `get()` casefolds its own
        `symbol` argument structurally, so it must find a row pinned
        under a DIFFERENT case than the one it is queried with -- not
        merely the SAME case the writer happened to use, which every
        other test in this class already exercises."""
        campaign = _make_campaign(conn, campaign_id="camp_tick_get_case_mismatch")
        repo = CampaignTickDatasetRepository(conn)

        pinned = repo.put_once(
            campaign.id,
            symbol="EURUSD",
            snapshot_json='{"symbol":"EURUSD"}',
            snapshot_sha256="a" * 64,
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

        assert repo.get(campaign.id, "eurusd") == pinned
        assert repo.get(campaign.id, "EurUsd") == pinned


def _connect_with_tick_dataset_race(
    db_path: str,
    race_pairs: list[tuple[int, str]],
    race_row: tuple[str, str, str],
) -> sqlite3.Connection:
    """A connection whose `.execute()` simulates a genuine concurrent
    writer winning `CampaignTickDatasetRepository.put_once()`'s own
    read-then-insert TOCTOU race -- mirrors
    `test_storage_schema_migration_013.py::_connect_with_robustness_
    config_race()`'s exact pattern, adapted to the `(campaign_id,
    symbol)` pair and the two-column race row (`snapshot_json`,
    `snapshot_sha256`, `recorded_at_utc`)."""

    class _RacingConnection(sqlite3.Connection):
        def execute(self, sql, *args, **kwargs):  # type: ignore[override]
            cursor = super().execute(sql, *args, **kwargs)
            if (
                race_pairs
                and sql.startswith("SELECT")
                and "FROM campaign_tick_datasets WHERE campaign_id = ? AND symbol = ?" in sql
            ):
                campaign_id, symbol = race_pairs.pop()
                other = sqlite3.connect(db_path, isolation_level=None)
                try:
                    other.execute("PRAGMA busy_timeout = 5000")
                    other.execute(
                        "INSERT INTO campaign_tick_datasets "
                        "(campaign_id, symbol, snapshot_json, snapshot_sha256, "
                        "recorded_at_utc) VALUES (?, ?, ?, ?, ?)",
                        (campaign_id, symbol, *race_row),
                    )
                finally:
                    other.close()
            return cursor

    conn = sqlite3.connect(db_path, isolation_level=None, factory=_RacingConnection)
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA recursive_triggers = ON")
    return conn


class TestPutOnceIntegrityErrorRace:
    """`put_once()`'s own read-then-insert TOCTOU race: the initial
    `self.get(campaign_id, symbol) is None` check and the INSERT that
    follows are two separate statements, so a concurrent FIRST writer
    for the SAME pair can win the schema-layer
    `UNIQUE(campaign_id, symbol)`/`campaign_tick_datasets_one_per_
    campaign_symbol` guard in between them. The resulting
    `sqlite3.IntegrityError` must never leak raw: an honest concurrent
    writer (identical snapshot) is a silent no-op, and a genuinely
    different concurrent snapshot still raises the typed
    `TickDatasetMismatchError`."""

    def test_race_with_identical_snapshot_is_a_no_op_verify(self, tmp_path: Path) -> None:
        db_path = str(tmp_path / "tick_race_identical.sqlite3")
        seed_conn = db.connect(db_path)
        campaign = _make_campaign(seed_conn, campaign_id="camp_tick_race_identical")
        seed_conn.close()

        race_row = ('{"symbol":"EURUSD"}', "a" * 64, "2020-01-01T00:00:00Z")
        # `"eurusd"`, NOT `"EURUSD"`: `put_once()` now casefolds its own
        # `symbol` argument BEFORE the `self.get()`/INSERT pair below
        # (Judgment Day round 2 FIX D), so the race winner's raw literal
        # INSERT must match that casefolded identity for the schema-layer
        # `UNIQUE(campaign_id, symbol)` guard to actually collide with
        # `put_once()`'s own attempted INSERT -- an uppercase race literal
        # would silently miss the collision this test exists to exercise.
        racing_conn = _connect_with_tick_dataset_race(
            db_path, [(campaign.id, "eurusd")], race_row
        )
        from rtb.storage import schema

        schema.apply_migrations(racing_conn)
        repo = CampaignTickDatasetRepository(racing_conn)

        try:
            record = repo.put_once(
                campaign.id,
                symbol="EURUSD",
                snapshot_json='{"symbol":"EURUSD"}',
                snapshot_sha256="a" * 64,
                recorded_at_utc="2020-01-01T00:00:01Z",
            )
        except sqlite3.IntegrityError:
            pytest.fail("concurrent-writer race leaked a raw sqlite3.IntegrityError")
        finally:
            racing_conn.close()

        assert record.campaign_id == campaign.id
        assert record.snapshot_json == '{"symbol":"EURUSD"}'

        verify_conn = db.connect(db_path)
        # `"eurusd"`: the persisted row's `symbol` column is the
        # casefolded identity (see the race-literal comment above); this
        # is a raw SQL query, not `CampaignTickDatasetRepository.get()`,
        # so it is NOT casefolded automatically and must match exactly.
        row = verify_conn.execute(
            "SELECT COUNT(*) FROM campaign_tick_datasets WHERE campaign_id = ? AND symbol = ?",
            (campaign.id, "eurusd"),
        ).fetchone()
        assert row[0] == 1
        verify_conn.close()

    def test_race_with_differing_snapshot_raises_typed_mismatch_not_raw_integrity_error(
        self, tmp_path: Path
    ) -> None:
        db_path = str(tmp_path / "tick_race_mismatch.sqlite3")
        seed_conn = db.connect(db_path)
        campaign = _make_campaign(seed_conn, campaign_id="camp_tick_race_mismatch")
        seed_conn.close()

        race_row = ('{"symbol":"EURUSD"}', "a" * 64, "2020-01-01T00:00:00Z")
        # `"eurusd"` -- see the identical comment in the no-op-verify race
        # test above: `put_once()` now casefolds `symbol` before its own
        # INSERT attempt, so the race literal must match that identity.
        racing_conn = _connect_with_tick_dataset_race(
            db_path, [(campaign.id, "eurusd")], race_row
        )
        from rtb.storage import schema

        schema.apply_migrations(racing_conn)
        repo = CampaignTickDatasetRepository(racing_conn)

        try:
            with pytest.raises(TickDatasetMismatchError):
                repo.put_once(
                    campaign.id,
                    symbol="EURUSD",
                    snapshot_json='{"symbol":"EURUSD","moved":true}',  # DIFFERS from race winner
                    snapshot_sha256="b" * 64,
                    recorded_at_utc="2020-01-01T00:00:01Z",
                )
            reloaded = repo.get(campaign.id, "EURUSD")
        finally:
            racing_conn.close()

        assert reloaded.snapshot_json == '{"symbol":"EURUSD"}'


def _write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


class TestPutOnceCaseInsensitiveSymbolIdentityConverges:
    """`rtb.tester.tickdata.snapshot_tick_dataset()`'s matcher is
    case-insensitive; its returned `TickDatasetSnapshot.symbol` is the
    CASEFOLDED identity for exactly that reason. This exercises the
    real snapshot -> `put_once()` path (not hand-built JSON literals
    like the rest of this file) end-to-end: a real terminal tree
    snapshotted once as `'EURUSD'` and once as `'eurusd'`, both pinned
    via `snapshot.symbol` (mirroring `rtb.orchestrator.driver`'s own
    seam), must converge on ONE row -- and a genuinely CHANGED tree
    must still raise `TickDatasetMismatchError`, never silently insert
    a second row for the same campaign/symbol pair."""

    def _pin(self, conn: sqlite3.Connection, campaign_id: int, terminal_dir: Path, symbol: str):
        snapshot = snapshot_tick_dataset(terminal_dir, symbol)
        snapshot_json = canonical_tick_dataset_json(snapshot)
        return CampaignTickDatasetRepository(conn).put_once(
            campaign_id,
            symbol=snapshot.symbol,
            snapshot_json=snapshot_json,
            snapshot_sha256=tick_dataset_sha256(snapshot_json),
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

    def test_upper_then_lower_case_against_same_tree_converges_on_one_row(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_tick_case_same_tree")
        terminal_dir = tmp_path / "terminal"
        _write(
            terminal_dir / "bases/Broker-Server/ticks/EURUSD/2020.01.tkc",
            b"real-tick-content",
        )

        first = self._pin(conn, campaign.id, terminal_dir, "EURUSD")
        second = self._pin(conn, campaign.id, terminal_dir, "eurusd")

        assert first.id == second.id
        assert first.symbol == "eurusd"
        row = conn.execute(
            "SELECT COUNT(*) FROM campaign_tick_datasets WHERE campaign_id = ?",
            (campaign.id,),
        ).fetchone()
        assert row[0] == 1

    def test_upper_then_lower_case_against_changed_tree_raises_mismatch(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_tick_case_changed_tree")
        terminal_dir = tmp_path / "terminal"
        _write(
            terminal_dir / "bases/Broker-Server/ticks/EURUSD/2020.01.tkc",
            b"real-tick-content",
        )

        self._pin(conn, campaign.id, terminal_dir, "EURUSD")

        # The terminal's own price cache moved between drives -- content
        # changed, same relative path.
        (terminal_dir / "bases/Broker-Server/ticks/EURUSD/2020.01.tkc").write_bytes(
            b"revised-tick-content"
        )

        with pytest.raises(TickDatasetMismatchError):
            self._pin(conn, campaign.id, terminal_dir, "eurusd")
