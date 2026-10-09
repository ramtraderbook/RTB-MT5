"""The extension's READ path is pure, under ONE approved filesystem exception.

"Pure" here means SELECT-only: no build, no migration, no backfill, no snapshot
regeneration, no tester launch and no application write -- the logical result and
the schema of every declared source stay untouched. The human-approved exception is
narrow and is MEASURED rather than assumed: SQLite itself may coordinate the exact
declared source through its own `-wal`/`-shm` files while the reader is a genuine
`mode=ro`/`query_only` connection. It does not cover an application-written sidecar,
an arbitrary file that merely matches a suffix, an appended application transaction,
a stale result, `immutable=1`/`nolock` on a mutable source or a disabled safety
check.

Four independent proofs, because they catch different regressions. The subprocess
proof shows the module graph a GET can reach contains neither the builder nor
`rtb.reporting` nor `rtb.tester`; the SQLite authorizer proof shows the statements
the projection actually prepares are reads, over the available, absent, malformed
and legacy states, so "it is pure when there is nothing to read" is not the claim. A
NEGATIVE CONTROL proves the guard the HTTP proof uses really refuses DML, DDL,
explicit transactions, checkpoints, journal/locking changes, Python-level writes
(including to this database's own sidecar names) and launches -- without it, an
empty refusal list would be consistent with a guard that refuses nothing. And the
FRESHNESS proof commits through a second connection to show that a pinned reader
keeps its snapshot until its own transaction boundary, that a fresh GET sees the
newly committed extension, and that none of those reads appended a write-ahead-log
frame.

What the doubles cannot see is stated where it matters: a Python-level patch cannot
observe SQLite's C-level or mmap effects, and the mechanism evidence for that came
from a separate synthetic native-watch probe, which is deliberately not rerun here.
"""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.backtest_snapshot_contract import (
    SUMMARY_NUMERIC_FIELDS,
    SUMMARY_TIMESTAMP_FIELDS,
    RichAnalysis,
    RunRole,
    SnapshotIdentity,
    rich_content_sha256,
)
from rtb.native_report import parse_report_bytes
from rtb.reporting.models import RunIdentity
from rtb.storage import db
from rtb.storage.backtest_snapshot_service import build_snapshot_write
from rtb.storage.backtest_snapshots import (
    SnapshotAssociation,
    SnapshotWrite,
    record_snapshot,
    snapshot_identity_rows,
    snapshot_projection,
)
from rtb.storage.evaluation_read_model import get_final_evaluation
from rtb.storage.ingest import CandidateStageBinding, StrategyBinding, ingest_report, run_hash
from rtb.storage.repositories import StrategyRepository
from tests.test_api_final_results import (
    _campaign,
    _candidate,
    _final_backtest,
    _seed_catalog,
)
from tests.test_backtest_snapshot import (
    TWO_SLICE_TARGET,
    control_operations,
    deal,
    raw_report,
    two_orphan_target,
)

NOW = datetime(2026, 9, 30, 12, 0, tzinfo=UTC)
RECORDED = "2026-09-30T12:00:00Z"
REPORT_BYTES = raw_report((deal(2, "in"), deal(3, "out")))

_WRITE_ACTIONS = tuple(
    getattr(sqlite3, name) for name in (
        "SQLITE_INSERT", "SQLITE_UPDATE", "SQLITE_DELETE", "SQLITE_PRAGMA",
        "SQLITE_CREATE_TABLE", "SQLITE_CREATE_INDEX", "SQLITE_CREATE_TRIGGER",
        "SQLITE_CREATE_VIEW", "SQLITE_DROP_TABLE", "SQLITE_DROP_INDEX",
        "SQLITE_DROP_TRIGGER", "SQLITE_DROP_VIEW", "SQLITE_ALTER_TABLE",
        "SQLITE_ATTACH", "SQLITE_DETACH", "SQLITE_REINDEX", "SQLITE_ANALYZE",
        "SQLITE_TRANSACTION", "SQLITE_SAVEPOINT",
    ) if hasattr(sqlite3, name)
)


def _seeded(tmp_path: Path, *, with_extension: bool) -> tuple[sqlite3.Connection, str, int]:
    """A run plus (optionally) its retained extension, on a temporary database."""
    conn = db.connect(tmp_path / "read.db")
    strategy = StrategyRepository(conn).register(
        strategy_id="strategy-read", version=1, magic_number=960_001,
        symbol="EURUSD", timeframe="H1", created_at_utc="2020-01-01T00:00:00Z",
    )
    campaign = _campaign(conn, "read")
    candidate = _candidate(conn, campaign.id, "read", lineage_strategy_id=strategy.strategy_id)
    binding = StrategyBinding(strategy.strategy_id, 1, 960_001, "EURUSD", "H1")
    stage = CandidateStageBinding(candidate_id=candidate.id, stage="in-sample",
                                  recorded_at_utc=RECORDED)
    report = parse_report_bytes(REPORT_BYTES)
    write: SnapshotWrite | None = None
    if with_extension:
        write = build_snapshot_write(
            REPORT_BYTES, report,
            identity=SnapshotIdentity(
                candidate_id=candidate.candidate_id,
                run_identity=run_hash(report, binding, stage),
                stage="in-sample", role=RunRole.INITIAL_IS,
            ),
            run_identity=RunIdentity(symbol="EURUSD", period="H1",
                                     candidate_id=candidate.candidate_id, stage="in-sample",
                                     window_from="2024-01-01", window_to="2024-03-01"),
            created_at=NOW, evidence_locator="fixture:retained-native-report",
        )
    result = ingest_report(conn, report, binding, ingested_at_utc=RECORDED,
                           candidate_stage=stage, snapshot=write)
    return conn, candidate.candidate_id, result.backtest_id


# --------------------------------------------------------------------------- #
# Module graph
# --------------------------------------------------------------------------- #


def test_the_read_path_module_graph_excludes_the_builder_reporting_and_tester() -> None:
    root = Path(__file__).resolve().parents[2]
    code = (
        "import json,sys; from pathlib import Path; "
        "import rtb.storage.final_results_report as projection; "
        "import rtb.storage.backtest_snapshots as repository; "
        "banned=('rtb.backtest_snapshot','rtb.backtest_snapshot_analysis','rtb.tester',"
        "'rtb.reporting','rtb.orchestrator','rtb.mcp','rtb.optimization'); "
        "forbidden=[n for n in sys.modules "
        "if any(n == b or n.startswith(b + '.') for b in banned)]; "
        "assert not forbidden, forbidden; "
        "print(json.dumps({'projection':str(Path(projection.__file__).resolve()),"
        "'repository':str(Path(repository.__file__).resolve())}))"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=root, text=True,
                            capture_output=True, check=True)
    paths = json.loads(result.stdout)
    assert Path(paths["projection"]).is_relative_to(root / "backend/src/rtb/storage")
    assert Path(paths["repository"]).is_relative_to(root / "backend/src/rtb/storage")


# --------------------------------------------------------------------------- #
# SELECT-only, over every state the projection can see
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("with_extension", [True, False])
def test_projection_prepares_reads_only(tmp_path: Path, with_extension: bool) -> None:
    conn, _candidate_id, backtest_id = _seeded(tmp_path, with_extension=with_extension)
    attempted: list[str] = []

    def authorizer(action: int, arg1: str | None, arg2: str | None,
                   _db: str | None, _source: str | None) -> int:
        if action in _WRITE_ACTIONS:
            attempted.append(f"{action}:{arg1}")
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    conn.set_authorizer(authorizer)
    try:
        projection = snapshot_projection(conn, backtest_id)
        snapshot_identity_rows(conn, backtest_id)
    finally:
        conn.set_authorizer(None)
    assert attempted == []
    assert projection["available"] is with_extension


def test_projection_never_creates_a_row_or_migrates_the_schema(tmp_path: Path) -> None:
    conn, _candidate_id, backtest_id = _seeded(tmp_path, with_extension=False)
    version_before = conn.execute("PRAGMA user_version").fetchone()[0]
    for _ in range(3):
        assert snapshot_projection(conn, backtest_id)["available"] is False
    assert conn.execute("SELECT COUNT(*) FROM backtest_snapshots").fetchone() == (0,)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == version_before


def test_malformed_persisted_payload_is_an_honest_absence(tmp_path: Path) -> None:
    conn, _candidate_id, backtest_id = _seeded(tmp_path, with_extension=True)
    row_id = snapshot_identity_rows(conn, backtest_id)[0].id
    # Test-owned corruption of a disposable database: the production trigger refuses
    # every UPDATE, which is exactly why it is dropped for this one statement.
    conn.execute("DROP TRIGGER backtest_snapshots_no_update")
    conn.execute("UPDATE backtest_snapshots SET snapshot_json='{}' WHERE id=?", (row_id,))
    projection = snapshot_projection(conn, backtest_id)
    assert projection["available"] is False
    assert projection["unavailable_reason"] == "persisted_snapshot_payload_is_malformed"
    # The retained bytes are still reported, so the evidence that EXISTS is visible
    # even when the typed payload cannot be read.
    assert projection["evidence"]["raw_report_sha256"] == hashlib.sha256(REPORT_BYTES).hexdigest()
    assert projection["evidence"]["raw_report_byte_length"] == len(REPORT_BYTES)


def test_raw_digest_mismatch_is_an_honest_absence(tmp_path: Path) -> None:
    conn, _candidate_id, backtest_id = _seeded(tmp_path, with_extension=True)
    row_id = snapshot_identity_rows(conn, backtest_id)[0].id
    conn.execute("DROP TRIGGER backtest_snapshots_no_update")
    conn.execute("UPDATE backtest_snapshots SET raw_report=? WHERE id=?",
                 (REPORT_BYTES + b"tampered", row_id))
    projection = snapshot_projection(conn, backtest_id)
    assert projection["available"] is False
    assert projection["unavailable_reason"] == (
        "retained_raw_bytes_do_not_match_their_recorded_digest"
    )


def _tamper_rich_snapshot_reference(conn: sqlite3.Connection, row_id: int) -> str:
    """Point the persisted rich payload at a foreign snapshot identity.

    Returns the tampered JSON TEXT so each caller decides what to persist; this
    helper deliberately does NOT hash anything, because the two cases below differ
    in exactly that: one stays self-consistent and one does not.
    """
    rich = json.loads(conn.execute(
        "SELECT rich_json FROM backtest_snapshots WHERE id=?", (row_id,)
    ).fetchone()[0])
    rich["snapshot_content_sha256"] = "0" * 64
    return json.dumps(rich)


def test_rich_payload_bound_to_another_snapshot_is_an_honest_absence(tmp_path: Path) -> None:
    """A SELF-CONSISTENT rich payload for a different snapshot is still absence.

    The tampered payload is re-hashed with the canonical `rich_content_sha256` and
    the row's own digest is updated with it, so the content-digest guard cannot
    answer for the binding guard: the refusal below is the binding check's, reached
    on evidence that is internally consistent. The write-once trigger is dropped for
    this one test-owned statement, exactly as its two neighbours above do.
    """
    conn, _candidate_id, backtest_id = _seeded(tmp_path, with_extension=True)
    row_id = snapshot_identity_rows(conn, backtest_id)[0].id
    tampered = RichAnalysis.model_validate_json(_tamper_rich_snapshot_reference(conn, row_id))
    conn.execute("DROP TRIGGER backtest_snapshots_no_update")
    conn.execute(
        "UPDATE backtest_snapshots SET rich_json=?, rich_content_sha256=? WHERE id=?",
        (tampered.to_json(), rich_content_sha256(tampered), row_id),
    )
    projection = snapshot_projection(conn, backtest_id)
    assert projection["available"] is False
    assert projection["unavailable_reason"] == (
        "persisted_rich_payload_is_bound_to_a_different_snapshot"
    )
    # The evidence that EXISTS stays visible even when the typed payload is refused.
    assert projection["evidence"]["raw_report_sha256"] == hashlib.sha256(REPORT_BYTES).hexdigest()


def test_tampered_rich_payload_without_rehashing_is_an_honest_absence(tmp_path: Path) -> None:
    """NEGATIVE CONTROL for the node above: corruption WITHOUT re-hashing stops early.

    Nothing recomputes the digest here, so the very first rich-payload check refuses
    and the binding check is never reached. Without this arm, the binding assertion
    above would be satisfied by the digest guard and would prove nothing about it.
    """
    conn, _candidate_id, backtest_id = _seeded(tmp_path, with_extension=True)
    row_id = snapshot_identity_rows(conn, backtest_id)[0].id
    conn.execute("DROP TRIGGER backtest_snapshots_no_update")
    conn.execute("UPDATE backtest_snapshots SET rich_json=? WHERE id=?",
                 (_tamper_rich_snapshot_reference(conn, row_id), row_id))
    projection = snapshot_projection(conn, backtest_id)
    assert projection["available"] is False
    assert projection["unavailable_reason"] == "persisted_rich_content_digest_mismatch"


# --------------------------------------------------------------------------- #
# The actual API surface
# --------------------------------------------------------------------------- #


def _client(path: Path, tmp_path: Path) -> TestClient:
    app = create_app(ApiSettings(db_path=path, registry_path=tmp_path / "terminals.yaml"))
    return TestClient(app, base_url="http://127.0.0.1")


def test_api_detail_reports_the_absent_extension_without_writing(tmp_path: Path) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    client = _client(database, tmp_path)
    candidate_id = client.get("/final-results-report").json()["items"][0]["candidate_id"]
    response = client.get(f"/final-results-report/{candidate_id}")
    assert response.status_code == 200
    snapshot = response.json()["exploratory_is"]["snapshot"]
    assert snapshot["available"] is False
    assert snapshot["unavailable_reason"] == "no_run_is_bound_to_the_initial_in_sample_stage"
    assert snapshot["groups"] == []
    # The summary section is absent BY NAME with its reason, never recomputed here.
    assert snapshot["summary"] == {
        "available": False,
        "unavailable_reason": "this_extension_version_predates_the_summary_section",
        "values": [],
        "timestamps": [],
        "time_context": None,
    }
    conn = sqlite3.connect(database)
    try:
        assert conn.execute("SELECT COUNT(*) FROM backtest_snapshots").fetchone() == (0,)
    finally:
        conn.close()


def test_api_detail_shows_the_organized_initial_extension(tmp_path: Path) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    client = _client(database, tmp_path)
    catalogue = client.get("/final-results-report").json()
    item = next(entry for entry in catalogue["items"] if entry["verdict"] == "rejected")
    candidate_id = item["candidate_id"]

    conn = db.connect(database)
    try:
        row = conn.execute(
            "SELECT c.id, c.lineage_strategy_id FROM candidates c WHERE c.candidate_id=?",
            (candidate_id,),
        ).fetchone()
        candidate_db_id, strategy_id = int(row[0]), str(row[1])
        # A SECOND strategy version, because the shared catalogue fixture already
        # owns version 1's run identity and magic number.
        StrategyRepository(conn).register(
            strategy_id=strategy_id, version=2, magic_number=700_002,
            symbol="EURUSD", timeframe="H1", created_at_utc="2020-01-01T00:00:00Z",
        )
        backtest_id = _final_backtest(
            conn, strategy_id=strategy_id, strategy_version=2, symbol="EURUSD", timeframe="H1",
            total_net_profit=25.0, max_drawdown=5.0, max_drawdown_percent=2.5,
            profit_factor=1.5, total_trades=1,
        )
        run_identity = str(conn.execute(
            "SELECT run_hash FROM backtests WHERE id=?", (backtest_id,)
        ).fetchone()[0])
        report = parse_report_bytes(REPORT_BYTES)
        write = build_snapshot_write(
            REPORT_BYTES, report,
            identity=SnapshotIdentity(
                candidate_id=candidate_id, run_identity=run_identity, stage="in-sample",
                role=RunRole.INITIAL_IS,
            ),
            run_identity=RunIdentity(symbol="EURUSD", period="H1", candidate_id=candidate_id,
                                     stage="in-sample", window_from="2024-01-01",
                                     window_to="2024-03-01"),
            created_at=NOW, evidence_locator="fixture:retained-native-report",
        )
        from rtb.storage.backtest_snapshots import record_snapshot

        record_snapshot(
            conn, backtest_id=backtest_id, candidate_db_id=candidate_db_id,
            recorded_at_utc=RECORDED, write=write, expected_stage="in-sample",
        )
        from rtb.storage.campaigns import CandidateBacktestRepository

        CandidateBacktestRepository(conn).record(
            candidate_id=candidate_db_id, stage="in-sample", backtest_id=backtest_id,
            recorded_at_utc=RECORDED,
        )
    finally:
        conn.close()

    response = client.get(f"/final-results-report/{candidate_id}")
    assert response.status_code == 200
    snapshot = response.json()["exploratory_is"]["snapshot"]
    assert snapshot["available"] is True
    assert snapshot["identity"]["role"] == "initial_is"
    assert snapshot["identity"]["run_identity"] == run_identity
    assert snapshot["evidence"]["retained_raw_report"] is True
    groups = {group["key"]: group for group in snapshot["groups"]}
    assert {"economy", "risk", "trades", "closing", "paired", "costs", "significance",
            "integrity", "evidence"} <= set(groups)
    assert snapshot["panels"]
    assert all(metric["unit"] for group in snapshot["groups"] for metric in group["metrics"])
    assert all(metric["basis"] for group in snapshot["groups"] for metric in group["metrics"])
    assert all(metric["status"] for group in snapshot["groups"] for metric in group["metrics"])
    notes = snapshot["notes"]
    assert any("realized balance" in note for note in notes)
    assert any("never inferred" in note for note in notes)


# --------------------------------------------------------------------------- #
# One candidate, three roles: distinct sentinels through reopen and the real GET
# --------------------------------------------------------------------------- #

# Distinct enough to be unmistakable in any payload: each role's run carries its
# own report, its own stored run identity, its own stage and its own attempt.
INITIAL_SENTINEL = 111.0
SELECTED_SENTINEL = 222.0
FINAL_SENTINEL = 333.0
# The value the SINGLE extension on a run shared by two candidates carries.
SHARED_SENTINEL = 777.0
# The OTHER candidate's own value when both retain their own extension on that run.
SHARED_OTHER_SENTINEL = 888.0


def _synthetic_report(net_profit: float) -> bytes:
    """A valid native report whose summary names `net_profit`."""
    return raw_report((deal(2, "in"), deal(3, "out")),
                      required={"Total Net Profit:": repr(net_profit)})


def _rejected_candidate(conn: sqlite3.Connection) -> tuple[str, int, str]:
    """The catalogue's rejected candidate, which owns a complete final evaluation."""
    row = conn.execute(
        "SELECT c.id, c.candidate_id, c.lineage_strategy_id FROM candidates c "
        "WHERE c.candidate_id LIKE 'cand%rejected%' OR c.candidate_id LIKE '%rejected%'"
    ).fetchone()
    assert row is not None
    return str(row[1]), int(row[0]), str(row[2])


def _extension_for(
    conn: sqlite3.Connection,
    *,
    candidate_id: str,
    candidate_db_id: int,
    strategy_id: str,
    version: int,
    stage: str,
    role: RunRole,
    net_profit: float,
    attempt: str | None = None,
) -> dict:
    """One role's extension on its OWN run, persisted through the real service."""
    magic = 990_000 + version
    StrategyRepository(conn).register(
        strategy_id=strategy_id, version=version, magic_number=magic, symbol="EURUSD",
        timeframe="H1", created_at_utc="2020-01-01T00:00:00Z",
    )
    backtest_id = _final_backtest(
        conn, strategy_id=strategy_id, strategy_version=version, symbol="EURUSD",
        timeframe="H1", total_net_profit=net_profit, max_drawdown=5.0,
        max_drawdown_percent=2.5, profit_factor=1.5, total_trades=1,
    )
    stored_identity = str(conn.execute(
        "SELECT run_hash FROM backtests WHERE id=?", (backtest_id,)
    ).fetchone()[0])
    raw = _synthetic_report(net_profit)
    write = build_snapshot_write(
        raw, parse_report_bytes(raw),
        identity=SnapshotIdentity(
            candidate_id=candidate_id, run_identity=stored_identity, stage=stage,
            role=role, attempt_identity=attempt,
        ),
        run_identity=RunIdentity(
            symbol="EURUSD", period="H1", candidate_id=candidate_id, stage=stage,
            window_from="2024-01-01", window_to="2024-03-01",
        ),
        created_at=NOW, evidence_locator="fixture:retained-native-report",
    )
    record_snapshot(
        conn, backtest_id=backtest_id, candidate_db_id=candidate_db_id,
        recorded_at_utc=RECORDED, write=write, expected_stage=stage,
    )
    return {
        "backtest_id": backtest_id, "run_identity": stored_identity, "stage": stage,
        "role": role, "net_profit": net_profit,
    }


def _all_three_roles(conn: sqlite3.Connection, database_candidate: tuple) -> dict:
    """Register the initial, selected and final extensions for one candidate."""
    candidate_id, candidate_db_id, strategy_id = database_candidate
    initial = _extension_for(
        conn, candidate_id=candidate_id, candidate_db_id=candidate_db_id,
        strategy_id=strategy_id, version=11, stage="in-sample", role=RunRole.INITIAL_IS,
        net_profit=INITIAL_SENTINEL,
    )
    selected = _extension_for(
        conn, candidate_id=candidate_id, candidate_db_id=candidate_db_id,
        strategy_id=strategy_id, version=12, stage="winner-revalidation",
        role=RunRole.SELECTED_IS, net_profit=SELECTED_SENTINEL, attempt="attempt-selected-1",
    )
    final = _extension_for(
        conn, candidate_id=candidate_id, candidate_db_id=candidate_db_id,
        strategy_id=strategy_id, version=13, stage="out-of-sample", role=RunRole.FINAL_OOS,
        net_profit=FINAL_SENTINEL, attempt="attempt-final-1",
    )
    from rtb.storage.campaigns import CandidateBacktestRepository

    CandidateBacktestRepository(conn).record(
        candidate_id=candidate_db_id, stage="in-sample", backtest_id=initial["backtest_id"],
        recorded_at_utc=RECORDED,
    )
    return {"initial": initial, "selected": selected, "final": final}


def test_one_candidate_keeps_three_distinct_role_sentinels_through_reopen(
    tmp_path: Path,
) -> None:
    """Three roles coexist for ONE candidate, and the initial one is never another.

    The uniqueness scope is run + stage + attempt + role + version, so the same
    candidate legitimately holds all three extensions at once. Each role carries a
    different report, so the values themselves are sentinels: the enriched GET must
    show the INITIAL run's numbers under `exploratory_is`, the selected-IS column is
    not filled from it, and the durable association survives a close/reopen.
    """
    database = tmp_path / "sentinels.db"
    _seed_catalog(database)
    conn = db.connect(database)
    try:
        roles = _all_three_roles(conn, _rejected_candidate(conn))
        candidate_id, _candidate_db_id, _strategy_id = _rejected_candidate(conn)
        rows = conn.execute(
            "SELECT role,stage,attempt_identity,backtest_id FROM backtest_snapshots "
            "ORDER BY role"
        ).fetchall()
    finally:
        conn.close()

    assert [str(row[0]) for row in rows] == ["final_oos", "initial_is", "selected_is"]
    assert len({str(row[3]) for row in rows}) == 3

    reopened = db.connect(database)
    try:
        for name, role, attempt in (
            ("initial", RunRole.INITIAL_IS, None),
            ("selected", RunRole.SELECTED_IS, "attempt-selected-1"),
            ("final", RunRole.FINAL_OOS, "attempt-final-1"),
        ):
            entry = roles[name]
            projection = snapshot_projection(reopened, entry["backtest_id"])
            assert projection["available"] is True
            assert projection["identity"]["role"] == role.value
            assert projection["identity"]["attempt_identity"] == attempt
            assert projection["identity"]["run_identity"] == entry["run_identity"]
            assert projection["evidence"]["persisted_generations"] == 1
            values = {item["field"]: item for item in projection["summary"]["values"]}
            assert values["net_profit"]["value"] == pytest.approx(entry["net_profit"])
    finally:
        reopened.close()

    client = _client(database, tmp_path)
    detail = client.get(f"/final-results-report/{candidate_id}")
    assert detail.status_code == 200
    snapshot = detail.json()["exploratory_is"]["snapshot"]
    assert snapshot["available"] is True
    assert snapshot["identity"]["role"] == "initial_is"
    assert snapshot["identity"]["attempt_identity"] is None
    assert snapshot["identity"]["run_identity"] == roles["initial"]["run_identity"]
    values = {item["field"]: item for item in snapshot["summary"]["values"]}
    assert values["net_profit"]["value"] == pytest.approx(INITIAL_SENTINEL)
    assert values["net_profit"]["value"] not in (
        pytest.approx(SELECTED_SENTINEL), pytest.approx(FINAL_SENTINEL),
    )
    # The initial column is filled from the initial run ONLY: the selected and final
    # runs keep their own identities and never stand in for it (U3 owns producing
    # those, so they are present here as durable storage fixtures).
    assert roles["selected"]["run_identity"] != roles["initial"]["run_identity"]
    assert roles["final"]["run_identity"] != roles["initial"]["run_identity"]


def test_the_enriched_get_exposes_the_full_nineteen_field_summary(tmp_path: Path) -> None:
    """Every `PerformanceSummary` field is visible through the API, by its own basis.

    Fifteen numeric fields with unit and population, four timestamps with the naive
    broker clock they were read on, and the dispatch's measured window alongside
    them. The deposit is not reported as the first trade, no stamp is given a UTC
    offset it does not have, and the fieldset is compared against the contract's
    declaration (which the build-side test pins to the dataclass itself).
    """
    database = tmp_path / "summary.db"
    _seed_catalog(database)
    conn = db.connect(database)
    try:
        roles = _all_three_roles(conn, _rejected_candidate(conn))
        candidate_id, _candidate_db_id, _strategy_id = _rejected_candidate(conn)
    finally:
        conn.close()

    client = _client(database, tmp_path)
    response = client.get(f"/final-results-report/{candidate_id}")
    assert response.status_code == 200
    snapshot = response.json()["exploratory_is"]["snapshot"]
    assert snapshot["identity"]["run_identity"] == roles["initial"]["run_identity"]

    summary = snapshot["summary"]
    assert summary["available"] is True
    assert summary["unavailable_reason"] is None
    values = {item["field"]: item for item in summary["values"]}
    stamps = {item["field"]: item for item in summary["timestamps"]}
    assert set(values) == set(SUMMARY_NUMERIC_FIELDS)
    assert set(stamps) == set(SUMMARY_TIMESTAMP_FIELDS)
    assert len(values) + len(stamps) == 19
    for item in summary["values"]:
        assert item["basis"] == "performance-summary-v1", item["field"]
        assert item["population"], item["field"]
        assert item["unit"], item["field"]
        assert item["reason"], item["field"]
        if item["status"] == "available":
            assert item["value"] is not None, item["field"]
        else:
            assert item["value"] is None, item["field"]
    for item in summary["timestamps"]:
        assert item["clock"] == "broker_server_naive_unknown_offset", item["field"]
        assert item["status"] == "available", item["field"]
        assert item["value"] and not item["value"].endswith("Z"), item["field"]
    assert stamps["first_trade_at"]["value"] == "2024-01-01T00:02:00"
    assert stamps["balance_series_starts_at"]["value"] == "2024-01-01T00:00:00"
    context = summary["time_context"]
    assert context["clock"] == "broker_server_naive_unknown_offset"
    assert (context["window_from"], context["window_to"]) == ("2024-01-01", "2024-03-01")
    assert context["window_status"] == "available"
    assert context["window_reason"] == "dispatch_supplied_measured_window"


def test_the_summary_renderer_is_served_by_the_api_asset_route(tmp_path: Path) -> None:
    """The basic initial UI is reachable from the API that serves the JSON.

    The nineteen fields must have genuine visible access, not a raw payload alone:
    the narrative page the route serves is the one that renders them, and it is
    served from the checkout rather than from a Python string literal.
    """
    database = tmp_path / "summary-asset.db"
    _seed_catalog(database)
    client = _client(database, tmp_path)
    page = client.get("/reports/final-results/page.js")
    assert page.status_code == 200
    assert "snapshot-summary" in page.text
    assert "first_trade_at" in page.text
    assert "balance_series_starts_at" in page.text


# --------------------------------------------------------------------------- #
# The ENRICHED GET is pure, under the ONE approved filesystem exception (B1)
# --------------------------------------------------------------------------- #
#
# The approved exception is narrow, and this file is where it is MEASURED rather
# than assumed: SQLite may coordinate the DECLARED source through its own
# `-wal`/`-shm` files while the reader is a genuine `mode=ro`/`query_only`
# connection. It does not cover an application-written sidecar, an arbitrary file
# that merely ends in a matching suffix, an appended application transaction, a
# stale result, `immutable=1`/`nolock` on a mutable source or a disabled safety
# check -- and the logical result (every byte of the main database, every count and
# the schema version) must be untouched by a read.
#
# TWO LAYERS, AND THE LIMIT OF EACH IS STATED RATHER THAN IMPLIED:
#
#   * SQLite's own authorizer and the statement trace classify what the read path
#     PREPARED. They see SQL, never C-level file I/O.
#   * Python-level write doubles classify what the read path's PYTHON code opened,
#     removed or launched. They cannot see a `-shm` mmap or a WAL frame write: an
#     earlier synthetic native-watch probe established that a genuinely read-only
#     WAL reader DOES rewrite the shared-memory index, and that mechanism evidence
#     is deliberately neither re-measured nor claimed here.
#
# What this file measures about FILES is the on-disk delta before and after a
# request -- a filesystem observation, not a claim about any mock.

# Every action that would mutate the database or take a transaction of its own. The
# read path opens its OWN connection per request, so the guard is installed on that
# connection and only for the exact request under test.
_DENIED_ACTIONS = tuple(
    getattr(sqlite3, name) for name in (
        "SQLITE_INSERT", "SQLITE_UPDATE", "SQLITE_DELETE", "SQLITE_CREATE_TABLE",
        "SQLITE_CREATE_INDEX", "SQLITE_CREATE_TRIGGER", "SQLITE_CREATE_VIEW",
        "SQLITE_DROP_TABLE", "SQLITE_DROP_INDEX", "SQLITE_DROP_TRIGGER",
        "SQLITE_DROP_VIEW", "SQLITE_ALTER_TABLE", "SQLITE_ATTACH", "SQLITE_DETACH",
        "SQLITE_REINDEX", "SQLITE_ANALYZE", "SQLITE_TRANSACTION", "SQLITE_SAVEPOINT",
    ) if hasattr(sqlite3, name)
)

_SQLITE_PRAGMA = getattr(sqlite3, "SQLITE_PRAGMA", None)

# `PRAGMA` is deliberately NOT denied wholesale: the reader's own path issues
# disclosed bookkeeping pragmas (`query_only`, `user_version`, `busy_timeout`,
# `foreign_keys`, `recursive_triggers`, and `journal_mode = WAL` on a database that
# is ALREADY WAL). What IS refused, by name, is a pragma that would checkpoint or
# change journal/locking behaviour -- the one class of effect the action-code check
# alone cannot classify.
_FORBIDDEN_PRAGMAS = (
    "wal_checkpoint", "wal_autocheckpoint", "locking_mode", "journal_size_limit",
)
_ALLOWED_JOURNAL_MODE_VALUES = ("", "wal", None)

_SQL_WRITE_KEYWORDS = (
    "insert", "update", "delete", "replace", "create", "drop", "alter",
    "attach", "detach", "reindex", "analyze", "vacuum",
)

_EMPTY_FILE_SHA256 = hashlib.sha256(b"").hexdigest()


class _WriteGuard:
    """The SQLite half of the read guard, plus the record of what it REFUSED.

    One object per request: `denied` is the anti-vacuity evidence (a list that must
    stay empty while a negative control in this same file proves it can fill), and
    `statements` is the prepared-statement trace.
    """

    def __init__(self) -> None:
        self.denied: list[str] = []
        self.statements: list[str] = []

    def authorizer(self, action: int, arg1: str | None, arg2: str | None,
                   _db: str | None, _source: str | None) -> int:
        if action in _DENIED_ACTIONS:
            self.denied.append(f"{action}:{arg1}")
            return sqlite3.SQLITE_DENY
        if _SQLITE_PRAGMA is not None and action == _SQLITE_PRAGMA and isinstance(arg1, str):
            name = arg1.casefold()
            value = arg2.casefold() if isinstance(arg2, str) else arg2
            if name.startswith(_FORBIDDEN_PRAGMAS) or (
                name == "journal_mode" and value not in _ALLOWED_JOURNAL_MODE_VALUES
            ):
                self.denied.append(f"pragma:{name}={value}")
                return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def arm(self, connection: sqlite3.Connection) -> sqlite3.Connection:
        connection.set_authorizer(self.authorizer)
        connection.set_trace_callback(self.statements.append)
        return connection


def _tree_identity(root: Path) -> dict[str, str]:
    """Hash every file under `root`, sidecars included."""
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*")) if path.is_file()
    }


def _native_sidecar_events(
    before: dict[str, str], after: dict[str, str], database: Path
) -> tuple[dict[str, str], set[str]]:
    """`(native, foreign)`: this source's own sidecar events vs anything else.

    `native` names each sidecar of the DECLARED source that was created, changed or
    removed, so the approved exception is reported as its own distinct set rather
    than folded into a tolerance. `foreign` is every other file that moved, and it
    must be empty: the exception covers one source's own `-wal`/`-shm`, never a name
    that merely ends in a matching suffix -- including SQLite's rollback `-journal`,
    which is a DIFFERENT journal mode.
    """
    declared = {f"{database.name}-wal", f"{database.name}-shm"}
    moved = {
        name for name in set(before) | set(after)
        if before.get(name) != after.get(name)
    }
    events = {}
    for name in sorted(moved & declared):
        if name not in before:
            events[name] = "created"
        elif name not in after:
            events[name] = "removed"
        else:
            events[name] = "changed"
    return events, moved - declared


def _assert_the_tree_is_untouched(
    before: dict[str, str], after: dict[str, str], database: Path
) -> dict[str, str]:
    """Assert the request changed nothing, and RETURN its native sidecar events.

    The main database must be byte-identical, and so must every other file that
    existed before the request -- with ONE disclosed exception: `-shm`, the
    shared-memory index a WAL reader must map and may therefore rewrite in place.
    `-wal` is not exempt even from being CHANGED: it carries committed frames, so it
    must be byte-identical if it already existed and EMPTY if it was created. A
    zero-byte write-ahead log proves no frame was appended, so neither a committed
    nor an uncommitted write reached the file.
    """
    native, foreign = _native_sidecar_events(before, after, database)
    assert foreign == set(), sorted(foreign)
    assert not Path(f"{database}-journal").exists(), "a rollback journal appeared"
    assert after.get(f"{database.name}-wal", _EMPTY_FILE_SHA256) == _EMPTY_FILE_SHA256, (
        "the write-ahead log gained frames"
    )
    shared_memory = f"{database.name}-shm"
    for name, digest in before.items():
        if name == shared_memory:
            continue  # mapped and rewritten in place by SQLite's own coordination
        assert after.get(name) == digest, name
    return native


def _refuse(*_args: object, **_kwargs: object) -> object:
    raise AssertionError("the read path attempted a forbidden operation")


def _python_write_doubles(monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuse every Python-level write, whatever the target path is CALLED.

    This layer says nothing about SQLite's own C-level file handling -- it cannot
    see a `-shm` mmap or a WAL frame write -- but it is the only layer that can
    speak about the read path's PYTHON code, and it refuses a write to a name that
    merely LOOKS like this database's own sidecar. That is exactly the exemption
    the contract does NOT grant, and the negative control below exercises it.
    """
    real_open = pathlib.Path.open

    def refusing_write_open(self: Path, mode: str = "r", *args: object, **kwargs: object):
        if any(flag in mode for flag in ("w", "a", "x", "+")):
            raise AssertionError(f"the read path opened {self} in mode {mode!r}")
        return real_open(self, mode, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(pathlib.Path, "open", refusing_write_open)
    for name in ("write_bytes", "write_text", "mkdir", "touch", "unlink", "rename",
                 "replace"):
        monkeypatch.setattr(pathlib.Path, name, _refuse)
    for name in ("remove", "rename", "replace", "rmdir", "unlink"):
        monkeypatch.setattr(os, name, _refuse)
    monkeypatch.setattr(subprocess, "Popen", _refuse)
    monkeypatch.setattr(subprocess, "run", _refuse)


def _journal_mode(database: Path) -> str:
    """The declared source's journal mode, read WITHOUT changing it.

    The word at header offset 18 is SQLite's OWN durable statement of the journal
    format (`1` = legacy rollback journal, `2` = write-ahead logging), so reading the
    file directly avoids asking a read-only connection to REPORT a mode it cannot
    change -- which is the very effect under measurement in the callers -- and it
    cannot alter what it measures.
    """
    header = (Path(database)).read_bytes()[:20]
    assert header[:16] == b"SQLite format 3\x00", f"{database} is not a SQLite database"
    write_version, read_version = header[18], header[19]
    assert write_version == read_version, (
        f"inconsistent journal-format words {write_version}/{read_version}"
    )
    return {1: "delete", 2: "wal"}.get(write_version, f"unknown-{write_version}")


def _refused_write_attempts(target: Path) -> tuple[Callable[[], object], ...]:
    """Every Python write shape a read path must not use, on ONE target path.

    The path is BOUND as a parameter, so each closure closes over this call's own
    path rather than over a loop variable -- which is what the negative control's
    three sidecar names would otherwise leave it doing.
    """
    return (
        lambda: target.open("wb"),
        lambda: target.write_bytes(b"x"),
        lambda: target.write_text("x"),
        lambda: target.touch(),
        lambda: target.unlink(),
        lambda: target.rename(target.with_suffix(".moved")),
        lambda: target.replace(target.with_suffix(".replaced")),
    )


def test_the_read_guard_refuses_writes_sql_and_launches_before_any_connect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guard is not vacuous, and the sidecar exception is NOT a filename rule.

    Proved BEFORE any connection is guarded for real: a Python-level write to this
    database's own `-wal`/`-shm`/`-journal` names is refused (the approved exception
    covers SQLite's native coordination, never an application write that merely
    matches a suffix), every launch is refused, and every forbidden SQL class --
    DML, DDL, an explicit transaction, a checkpoint, a journal-mode change and a
    locking change -- is refused by the authorizer itself.

    Without this control, the `denied == []` assertions on the real GET would be
    equally consistent with a guard that refuses nothing at all.
    """
    database = tmp_path / "guard.db"
    _seed_catalog(database)
    _python_write_doubles(monkeypatch)
    # The database's OWN `-wal`/`-shm` names AND arbitrary names that merely end in
    # a matching suffix: the approved exception covers SQLite's native coordination
    # of the declared source, so an application write is refused on every one of
    # them -- the suffix buys nothing.
    for name in (f"{database.name}-wal", f"{database.name}-shm",
                 f"{database.name}-journal", f"{database.name}-wal-extra",
                 f"{database.name}-wal.backup", f"{database.name}-shm2",
                 f"{database.name}-journal.old", "foreign.db-wal", "notes.shm"):
        for attempt in _refused_write_attempts(tmp_path / name):
            with pytest.raises(AssertionError):
                attempt()
    for launch in (lambda: subprocess.run(["true"]), lambda: subprocess.Popen(["true"])):
        with pytest.raises(AssertionError):
            launch()
    with pytest.raises(AssertionError):
        os.remove(database)

    guard = _WriteGuard()
    connection = sqlite3.connect(database)
    try:
        guard.arm(connection)
        for statement in (
            "BEGIN", "SAVEPOINT probe",
            "INSERT INTO backtests (id) VALUES (1)",
            "UPDATE backtests SET id=1", "DELETE FROM backtests",
            "CREATE TABLE guard_probe (id INTEGER)",
            "DROP TABLE backtests", "ALTER TABLE backtests RENAME TO backtests_probe",
            "ATTACH DATABASE ':memory:' AS guard_probe_db",
            "PRAGMA wal_checkpoint(FULL)", "PRAGMA wal_autocheckpoint=0",
            "PRAGMA journal_mode=DELETE", "PRAGMA locking_mode=EXCLUSIVE",
            "PRAGMA journal_size_limit=0",
        ):
            before = len(guard.denied)
            with pytest.raises(sqlite3.DatabaseError):
                connection.execute(statement)
            assert len(guard.denied) > before, statement
        # The statements the reader really issues are NOT refused, so the guard is a
        # boundary rather than a blanket denial. `journal_mode = WAL` is the reader's
        # own disclosed statement and its RESULT is measured, not assumed: the
        # database is already WAL, so it changes nothing.
        assert str(connection.execute("PRAGMA journal_mode=WAL").fetchone()[0]).casefold() == (
            "wal"
        )
        assert connection.execute("PRAGMA user_version").fetchone() is not None
        assert connection.execute("SELECT COUNT(*) FROM backtest_snapshots").fetchone() == (0,)
        # `query_only` is a setter with no result row, so it is asserted by READING
        # the state back rather than by a row the statement never returns.
        connection.execute("PRAGMA query_only=ON")
        assert int(connection.execute("PRAGMA query_only").fetchone()[0]) == 1
    finally:
        connection.close()
    assert guard.denied, "the negative control must have refused every statement above"


@pytest.mark.parametrize("with_extension", [True, False])
def test_the_enriched_get_performs_no_write_change_or_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_extension: bool,
) -> None:
    """The ACTUAL route over an ACTUAL request, with every write surface refused.

    An import-graph or projection-only guard cannot show this: the API opens its
    OWN connection per request (`rtb.api.deps.get_conn` -> `db.connect`), which is
    also the path that would migrate, and the request runs inside a threadpool
    behind ASGI. So the database is seeded and CLOSED first, the app is built, and
    only then -- for the exact GET -- are installed a SQLite authorizer that refuses
    every mutating action, an explicit transaction, a checkpoint or a journal-mode
    change, a statement trace, filesystem write doubles and process-launch doubles.

    The guard's refusals are NOT taken on faith: the control above proves each one
    fires, including a Python-level write to this database's own `-wal`/`-shm`
    names. What this test then measures is the request itself -- the statements it
    prepared, the on-disk delta it caused with its native `-wal`/`-shm` events
    identified separately, the journal mode it left behind, and the persisted
    extension compared with the served payload through a fresh connection.

    Both the enriched and the legacy-absent states are exercised, so "pure when
    there is nothing to read" is not the claim.
    """
    from rtb.api import deps as api_deps
    from rtb.storage import final_results_report as read_projection

    database = tmp_path / "purity.db"
    _seed_catalog(database)
    seeded = db.connect(database)
    try:
        candidate_id, _candidate_db_id, _strategy_id = _rejected_candidate(seeded)
        roles = _all_three_roles(seeded, _rejected_candidate(seeded)) if with_extension else None
        version_before = int(seeded.execute("PRAGMA user_version").fetchone()[0])
        counts_before = {
            table: int(seeded.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in ("backtests", "deals", "backtest_snapshots", "schema_migrations",
                          "candidate_backtests")
        }
    finally:
        seeded.close()

    # The app is built BEFORE the guard, so nothing the read path needs is denied.
    client = _client(database, tmp_path)
    # Measured BEFORE the tree snapshot, because reading the mode maps SQLite's own
    # shared-memory index and that side effect belongs to the baseline, not to the
    # delta the request is accused of causing.
    journal_before = _journal_mode(database)
    assert journal_before == "wal"
    before = _tree_identity(tmp_path)

    guard = _WriteGuard()
    statements = guard.statements
    denied = guard.denied

    def arm(connection: sqlite3.Connection) -> sqlite3.Connection:
        return guard.arm(connection)

    # The route under test reaches the database through the storage projection's
    # OWN read-only connection factory, so that is where the guard has to be
    # installed; the API dependency is guarded too, because the typed sibling route
    # resolves its connection through it.
    real_sqlite_connect = sqlite3.connect

    def guarded_sqlite_connect(*args: object, **kwargs: object) -> sqlite3.Connection:
        return arm(real_sqlite_connect(*args, **kwargs))  # type: ignore[arg-type]

    class _GuardedSqlite:
        connect = staticmethod(guarded_sqlite_connect)

        def __getattr__(self, name: str) -> object:
            return getattr(sqlite3, name)

    real_connect = api_deps.connect

    def guarded_connect(path: object, **kwargs: object) -> sqlite3.Connection:
        return arm(real_connect(path, **kwargs))  # type: ignore[arg-type]

    monkeypatch.setattr(read_projection, "sqlite3", _GuardedSqlite())
    monkeypatch.setattr(api_deps, "connect", guarded_connect)
    _python_write_doubles(monkeypatch)

    response = client.get(f"/final-results-report/{candidate_id}")

    # Nothing mutating was even PREPARED, and nothing was refused either.
    assert denied == []
    assert statements, "the traced connection must have run its reads"
    for statement in statements:
        text = statement.strip().rstrip(";").casefold()
        assert text.split(" ", 1)[0] not in _SQL_WRITE_KEYWORDS, statement
        assert "pragma user_version =" not in text, statement
        # No application checkpoint, and no journal/locking change: the only
        # journal statement the reader may issue is its own disclosed no-op, whose
        # RESULT is measured to be unchanged below.
        assert "wal_checkpoint" not in text, statement
        assert "wal_autocheckpoint" not in text, statement
        assert not text.startswith("pragma locking_mode"), statement
        if text.startswith("pragma journal_mode"):
            assert text in {"pragma journal_mode = wal", "pragma journal_mode"}, statement
        if text.startswith("pragma"):
            name = text.partition(" ")[2].split("=", 1)[0].split("(", 1)[0].strip()
            assert name not in _FORBIDDEN_PRAGMAS, statement

    assert response.status_code == 200
    snapshot = response.json()["exploratory_is"]["snapshot"]
    assert snapshot["available"] is with_extension

    after = _tree_identity(tmp_path)
    native = _assert_the_tree_is_untouched(before, after, database)
    # The approved exception, identified separately instead of tolerated in bulk.
    assert set(native) <= {f"{database.name}-wal", f"{database.name}-shm"}, native

    # A second identical GET, still under the guard, changes nothing either.
    again = client.get(f"/final-results-report/{candidate_id}")
    assert again.status_code == 200 and again.json() == response.json()
    second_native = _assert_the_tree_is_untouched(before, _tree_identity(tmp_path), database)
    assert set(second_native) <= {f"{database.name}-wal", f"{database.name}-shm"}
    assert denied == []
    # The journal mode the request left behind is the one it found, and no rollback
    # journal was ever created for this source.
    assert _journal_mode(database) == journal_before
    assert not Path(f"{database}-journal").exists()

    # The served payload is the PERSISTED extension, compared through another
    # connection opened after the request: identity, basis and versions agree.
    reopened = db.connect(database)
    try:
        assert int(reopened.execute("PRAGMA user_version").fetchone()[0]) == version_before
        for table, expected in counts_before.items():
            assert reopened.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == expected
        if roles is not None:
            retained = snapshot_identity_rows(reopened, roles["initial"]["backtest_id"])[0]
            assert snapshot["identity"]["run_identity"] == retained.run_identity
            assert snapshot["identity"]["role"] == retained.role
            assert snapshot["identity"]["calculation_version"] == retained.calculation_version
            assert snapshot["identity"]["rich_calculation_version"] == (
                retained.rich_calculation_version
            )
            assert snapshot["evidence"]["report_sha256"] == retained.report_sha256
            assert snapshot["evidence"]["snapshot_content_sha256"] == (
                retained.snapshot_content_sha256
            )
            assert snapshot["evidence"]["rich_content_sha256"] == retained.rich_content_sha256
    finally:
        reopened.close()


# --------------------------------------------------------------------------- #
# Freshness across a real commit, and the paired-slice population through the API
# --------------------------------------------------------------------------- #


def _bind_initial_run(
    database: Path, *, version: int = 2, magic_number: int = 700_002,
) -> tuple[str, str, int, int]:
    """Bind ONE in-sample run to the catalogue's rejected candidate, NO extension.

    The SHARED catalogue fixture already owns strategy version 1's run identity and
    magic number, so this registers its own version. Everything goes through the
    real persistence services and the real stage association, so the initial reader
    resolves this run and its own (absent) extension scope.
    """
    from rtb.storage.campaigns import CandidateBacktestRepository

    connection = db.connect(database)
    try:
        candidate_id, candidate_db_id, strategy_id = _rejected_candidate(connection)
        StrategyRepository(connection).register(
            strategy_id=strategy_id, version=version, magic_number=magic_number,
            symbol="EURUSD", timeframe="H1", created_at_utc="2020-01-01T00:00:00Z",
        )
        backtest_id = _final_backtest(
            connection, strategy_id=strategy_id, strategy_version=version, symbol="EURUSD",
            timeframe="H1", total_net_profit=25.0, max_drawdown=5.0,
            max_drawdown_percent=2.5, profit_factor=1.5, total_trades=1,
        )
        run_identity = str(connection.execute(
            "SELECT run_hash FROM backtests WHERE id=?", (backtest_id,)
        ).fetchone()[0])
        CandidateBacktestRepository(connection).record(
            candidate_id=candidate_db_id, stage="in-sample", backtest_id=backtest_id,
            recorded_at_utc=RECORDED,
        )
    finally:
        connection.close()
    return candidate_id, run_identity, backtest_id, candidate_db_id


def _record_role(
    conn: sqlite3.Connection, *, candidate_id: str, candidate_db_id: int, backtest_id: int,
    run_identity: str, raw: bytes, role: RunRole, stage: str, attempt: str | None,
) -> None:
    """Record ONE extension for an existing run, through the real write service."""
    write = build_snapshot_write(
        raw, parse_report_bytes(raw),
        identity=SnapshotIdentity(
            candidate_id=candidate_id, run_identity=run_identity, stage=stage,
            role=role, attempt_identity=attempt,
        ),
        run_identity=RunIdentity(symbol="EURUSD", period="H1", candidate_id=candidate_id,
                                 stage=stage, window_from="2024-01-01",
                                 window_to="2024-03-01"),
        created_at=NOW, evidence_locator="fixture:retained-native-report",
    )
    record_snapshot(
        conn, backtest_id=backtest_id, candidate_db_id=candidate_db_id,
        recorded_at_utc=RECORDED, write=write, expected_stage=stage,
    )


def _commit_extension(database: Path, **kwargs: object) -> None:
    """Commit ONE extension on its own connection (a writer commit)."""
    connection = db.connect(database)
    try:
        _record_role(connection, **kwargs)  # type: ignore[arg-type]
    finally:
        connection.close()


# The DECLARED association of each role, as its own producer writes it: the role,
# the stage the dispatch is bound to, and the attempt identity (None is the initial
# producer's no-attempt sentinel, stored as '').
INITIAL_ROLE: tuple[RunRole, str, str | None] = (RunRole.INITIAL_IS, "in-sample", None)
SELECTED_ROLE: tuple[RunRole, str, str | None] = (
    RunRole.SELECTED_IS, "winner-revalidation", "attempt-selected-1"
)
FINAL_ROLE: tuple[RunRole, str, str | None] = (
    RunRole.FINAL_OOS, "out-of-sample", "attempt-final-1"
)


def _one_run_with_extensions(
    conn: sqlite3.Connection, *, candidate_id: str, candidate_db_id: int, strategy_id: str,
    extensions: tuple[tuple[float, tuple[RunRole, str, str | None]], ...],
    version: int = 16,
) -> tuple[str, int]:
    """ONE immutable run carrying exactly the extension roles the caller names.

    `extensions` is ordered: the rows are inserted in the order given, so a caller
    can put the initial row FIRST or LAST and prove the read does not depend on it.
    The run is also bound to the candidate's `in-sample` stage, which is what the
    initial reader resolves its run from.
    """
    from rtb.storage.campaigns import CandidateBacktestRepository

    StrategyRepository(conn).register(
        strategy_id=strategy_id, version=version, magic_number=990_700 + version,
        symbol="EURUSD", timeframe="H1", created_at_utc="2020-01-01T00:00:00Z",
    )
    backtest_id = _final_backtest(
        conn, strategy_id=strategy_id, strategy_version=version, symbol="EURUSD",
        timeframe="H1", total_net_profit=25.0, max_drawdown=5.0,
        max_drawdown_percent=2.5, profit_factor=1.5, total_trades=1,
    )
    run_identity = str(conn.execute(
        "SELECT run_hash FROM backtests WHERE id=?", (backtest_id,)
    ).fetchone()[0])
    for sentinel, (role, stage, attempt) in extensions:
        _record_role(
            conn, candidate_id=candidate_id, candidate_db_id=candidate_db_id,
            backtest_id=backtest_id, run_identity=run_identity,
            raw=_synthetic_report(sentinel), role=role, stage=stage, attempt=attempt,
        )
    CandidateBacktestRepository(conn).record(
        candidate_id=candidate_db_id, stage="in-sample", backtest_id=backtest_id,
        recorded_at_utc=RECORDED,
    )
    return run_identity, backtest_id


def _initial_association() -> SnapshotAssociation:
    """The DECLARED scope of the initial in-sample dispatch."""
    return SnapshotAssociation(role=RunRole.INITIAL_IS, stage="in-sample")


def _attach_initial_extension(
    database: Path, raw: bytes, *, version: int = 2, magic_number: int = 700_002,
) -> tuple[str, str, int, int]:
    """Bind the initial run and attach its CORRECT initial extension.

    The scope is the one the initial producer declares -- role `initial_is`, the
    `in-sample` stage binding and the no-attempt sentinel -- never the newest row on
    the run.
    """
    candidate_id, run_identity, backtest_id, candidate_db_id = _bind_initial_run(
        database, version=version, magic_number=magic_number
    )
    _commit_extension(
        database, candidate_id=candidate_id, candidate_db_id=candidate_db_id,
        backtest_id=backtest_id, run_identity=run_identity, raw=raw,
        role=RunRole.INITIAL_IS, stage="in-sample", attempt=None,
    )
    return candidate_id, run_identity, backtest_id, candidate_db_id


def _summary_value(snapshot: dict, field: str) -> object:
    return next(
        item["value"] for item in snapshot["summary"]["values"] if item["field"] == field
    )


def test_a_committed_initial_extension_reaches_a_fresh_get_at_its_transaction_boundary(
    tmp_path: Path,
) -> None:
    """Freshness proved on the CORRECT data, never on a role cross-contamination.

    The approved alternative permits SQLite's own `-wal`/`-shm` coordination of the
    exact declared source while the reader is a genuine `mode=ro`/`query_only`
    connection. What that exception must PRESERVE, measured on the payload a reader
    actually asks for:

    * the initial scope starts ABSENT (the run is bound, nothing retained yet);
    * a writer commit of the CORRECT initial extension is invisible to an already
      pinned reader until that reader's own transaction boundary, and visible
      immediately after it;
    * a FRESH GET sees it -- and KEEPS seeing it after newer FOREIGN extensions
      (selected-IS and final-OOS) are committed on the same run, which are the rows
      that must never answer for the initial column;
    * none of those reads appended a write-ahead-log frame, changed the journal
      format or produced a rollback journal.

    The keep-alive connection is deliberate: without it SQLite would checkpoint and
    remove the log when a request's own connection closes, and the frame-level claim
    would be vacuous.
    """
    database = tmp_path / "freshness.db"
    _seed_catalog(database)
    candidate_id, run_identity, backtest_id, candidate_db_id = _bind_initial_run(database)
    client = _client(database, tmp_path)
    first = client.get(f"/final-results-report/{candidate_id}")
    assert first.status_code == 200
    absent = first.json()["exploratory_is"]["snapshot"]
    assert absent["available"] is False
    assert absent["unavailable_reason"] == (
        "no_retained_extension_for_the_declared_association"
    )
    assert absent["identity"] is None and absent["groups"] == []

    def initial_row(client_: TestClient) -> dict:
        response = client_.get(f"/final-results-report/{candidate_id}")
        assert response.status_code == 200
        snapshot = response.json()["exploratory_is"]["snapshot"]
        assert snapshot["identity"]["role"] == "initial_is"
        assert snapshot["identity"]["attempt_identity"] is None
        assert snapshot["identity"]["run_identity"] == run_identity
        return snapshot

    keep_alive = db.connect(database)
    try:
        log = tmp_path / f"{database.name}-wal"
        pinned = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)
        try:
            pinned.execute("PRAGMA query_only=ON")
            pinned.execute("BEGIN")
            assert snapshot_projection(
                pinned, backtest_id, association=_initial_association()
            )["available"] is False

            # THE WRITER COMMIT: the first, CORRECT initial extension.
            _commit_extension(
                database, candidate_id=candidate_id, candidate_db_id=candidate_db_id,
                backtest_id=backtest_id, run_identity=run_identity,
                raw=_synthetic_report(INITIAL_SENTINEL), role=RunRole.INITIAL_IS,
                stage="in-sample", attempt=None,
            )
            committed_wal = log.read_bytes()

            # The pinned reader keeps ITS OWN snapshot until its own boundary.
            held = snapshot_projection(
                pinned, backtest_id, association=_initial_association()
            )
            assert held["available"] is False
            assert held["unavailable_reason"] == (
                "no_retained_extension_for_the_declared_association"
            )

            pinned.rollback()
            after_boundary = snapshot_projection(
                pinned, backtest_id, association=_initial_association()
            )
            assert after_boundary["available"] is True
            assert after_boundary["identity"]["role"] == "initial_is"
            assert _summary_value(after_boundary, "net_profit") == INITIAL_SENTINEL
        finally:
            pinned.close()

        # A FRESH GET sees the newly committed CORRECT initial extension.
        committed = initial_row(client)
        assert _summary_value(committed, "net_profit") == INITIAL_SENTINEL
        assert committed["evidence"]["persisted_generations"] == 1
        # Every read so far left the log byte-identical: a reader appended no frame
        # and no checkpoint truncated the frames the writer committed.
        assert log.read_bytes() == committed_wal

        # NEWER foreign extensions on the SAME run must not answer for the initial
        # column, and must not disturb its retained bytes.
        _commit_extension(
            database, candidate_id=candidate_id, candidate_db_id=candidate_db_id,
            backtest_id=backtest_id, run_identity=run_identity,
            raw=_synthetic_report(SELECTED_SENTINEL), role=RunRole.SELECTED_IS,
            stage="winner-revalidation", attempt="attempt-selected-1",
        )
        _commit_extension(
            database, candidate_id=candidate_id, candidate_db_id=candidate_db_id,
            backtest_id=backtest_id, run_identity=run_identity,
            raw=_synthetic_report(FINAL_SENTINEL), role=RunRole.FINAL_OOS,
            stage="out-of-sample", attempt="attempt-final-1",
        )
        foreign_wal = log.read_bytes()
        assert len(snapshot_identity_rows(
            db.connect(database), backtest_id
        )) == 3
        still_initial = initial_row(client)
        assert _summary_value(still_initial, "net_profit") == INITIAL_SENTINEL
        assert still_initial["evidence"]["persisted_generations"] == 1
        assert log.read_bytes() == foreign_wal
        assert not Path(f"{database}-journal").exists()
        assert _journal_mode(database) == "wal"
    finally:
        keep_alive.close()


def test_the_tree_comparison_rejects_unrelated_native_suffix_events(tmp_path: Path) -> None:
    """Only the DECLARED source's own `-wal`/`-shm` are tolerated, by EXACT name.

    A file that merely ends in a matching suffix is a foreign event: the comparison
    classifies it as one and refuses, exactly as it does when the declared source's
    own write-ahead log carries frames -- or when a rollback journal exists on disk.
    Nothing here trusts a pattern, so "close enough" is never enough.
    """
    database = tmp_path / "declared.db"
    before = {"declared.db": "a" * 64}
    allowed = {"declared.db": "a" * 64, "declared.db-shm": "b" * 64}

    native, foreign = _native_sidecar_events(before, allowed, database)
    assert foreign == set()
    assert native == {"declared.db-shm": "created"}
    assert _assert_the_tree_is_untouched(before, allowed, database) == native

    # The same source's own `-wal` may be CREATED empty but never gain frames.
    framed = {"declared.db": "a" * 64, "declared.db-wal": "c" * 64}
    native, foreign = _native_sidecar_events(before, framed, database)
    assert foreign == set() and native == {"declared.db-wal": "created"}
    with pytest.raises(AssertionError):
        _assert_the_tree_is_untouched(before, framed, database)

    # Anything else that moved is foreign, whatever suffix it ends in.
    for name in ("declared.db-wal-extra", "declared.db-wal.backup", "declared.db-shm2",
                 "other.db-wal", "notes.shm", "declared.db-journal"):
        polluted = dict(allowed, **{name: "c" * 64})
        native, foreign = _native_sidecar_events(before, polluted, database)
        assert foreign == {name}, name
        with pytest.raises(AssertionError):
            _assert_the_tree_is_untouched(before, polluted, database)

    # A rollback journal ON DISK is refused by its own check even when the compared
    # trees agree, so the claim does not rest on the classifier alone.
    journal = Path(f"{database}-journal")
    journal.write_bytes(b"")
    try:
        with pytest.raises(AssertionError):
            _assert_the_tree_is_untouched(before, allowed, database)
    finally:
        journal.unlink()


@pytest.mark.parametrize("initial_last", [False, True])
def test_the_initial_get_returns_only_the_declared_initial_role_of_one_run(
    tmp_path: Path, initial_last: bool,
) -> None:
    """ONE canonical run holding all three roles: the initial read is EXACT.

    Insert order is varied because "the newest row on the run" is exactly what must
    NOT decide the initial column. The initial scope is DECLARED -- role
    `initial_is`, the `in-sample` binding this reader resolved, and the initial
    producer's no-attempt sentinel -- and only a row matching all of it answers.
    """
    database = tmp_path / f"one-run-roles-{initial_last}.db"
    _seed_catalog(database)
    extensions = (
        (INITIAL_SENTINEL, INITIAL_ROLE),
        (SELECTED_SENTINEL, SELECTED_ROLE),
        (FINAL_SENTINEL, FINAL_ROLE),
    )
    if initial_last:
        extensions = (*extensions[1:], extensions[0])
    conn = db.connect(database)
    try:
        candidate_id, candidate_db_id, strategy_id = _rejected_candidate(conn)
        run_identity, backtest_id = _one_run_with_extensions(
            conn, candidate_id=candidate_id, candidate_db_id=candidate_db_id,
            strategy_id=strategy_id, extensions=extensions,
        )
        stored = snapshot_identity_rows(conn, backtest_id)
    finally:
        conn.close()

    # The premise, asserted rather than assumed: ONE run, THREE roles, one identity,
    # and the newest row is the initial one only when it was inserted last.
    assert len(stored) == 3
    assert {row.role for row in stored} == {"initial_is", "selected_is", "final_oos"}
    assert len({row.run_identity for row in stored}) == 1
    assert stored[0].role == ("initial_is" if initial_last else "final_oos")

    client = _client(database, tmp_path)
    detail = client.get(f"/final-results-report/{candidate_id}")
    assert detail.status_code == 200
    snapshot = detail.json()["exploratory_is"]["snapshot"]
    assert snapshot["available"] is True
    assert snapshot["identity"]["role"] == "initial_is"
    assert snapshot["identity"]["attempt_identity"] is None
    assert snapshot["identity"]["stage"] == "in-sample"
    assert snapshot["identity"]["run_identity"] == run_identity
    assert snapshot["evidence"]["persisted_generations"] == 1
    assert _summary_value(snapshot, "net_profit") == INITIAL_SENTINEL
    assert _summary_value(snapshot, "net_profit") not in (
        pytest.approx(SELECTED_SENTINEL), pytest.approx(FINAL_SENTINEL),
    )


def test_the_initial_get_is_absent_when_the_run_carries_only_foreign_roles(
    tmp_path: Path,
) -> None:
    """A selected-IS or final-OOS extension never stands in for the initial one."""
    database = tmp_path / "foreign-only.db"
    _seed_catalog(database)
    conn = db.connect(database)
    try:
        candidate_id, candidate_db_id, strategy_id = _rejected_candidate(conn)
        run_identity, backtest_id = _one_run_with_extensions(
            conn, candidate_id=candidate_id, candidate_db_id=candidate_db_id,
            strategy_id=strategy_id,
            extensions=((SELECTED_SENTINEL, SELECTED_ROLE), (FINAL_SENTINEL, FINAL_ROLE)),
        )
        stored = snapshot_identity_rows(conn, backtest_id)
        initial = snapshot_projection(
            conn, backtest_id, association=_initial_association()
        )
    finally:
        conn.close()
    assert {row.role for row in stored} == {"selected_is", "final_oos"}
    assert initial["available"] is False
    assert initial["unavailable_reason"] == (
        "no_retained_extension_for_the_declared_association"
    )
    assert initial["identity"] is None and initial["evidence"] is None
    assert initial["groups"] == [] and initial["panels"] == []
    assert initial["summary"]["available"] is False

    client = _client(database, tmp_path)
    detail = client.get(f"/final-results-report/{candidate_id}")
    assert detail.status_code == 200
    snapshot = detail.json()["exploratory_is"]["snapshot"]
    assert snapshot["available"] is False
    assert snapshot["unavailable_reason"] == (
        "no_retained_extension_for_the_declared_association"
    )
    assert snapshot["identity"] is None and snapshot["groups"] == []
    assert snapshot["summary"]["values"] == [] and snapshot["summary"]["timestamps"] == []


def test_the_initial_get_never_answers_from_a_foreign_stage_or_attempt(
    tmp_path: Path,
) -> None:
    """An INITIAL-role row with a foreign stage or attempt is still not the answer.

    Role alone is not the association: the initial producer writes the `in-sample`
    stage and the no-attempt sentinel, so a row that carries the initial role under
    a different stage or attempt belongs to a DIFFERENT association and must not be
    substituted into the initial column.
    """
    database = tmp_path / "foreign-stage.db"
    _seed_catalog(database)
    conn = db.connect(database)
    try:
        candidate_id, candidate_db_id, strategy_id = _rejected_candidate(conn)
        foreign_initial: tuple[RunRole, str, str | None] = (
            RunRole.INITIAL_IS, "winner-revalidation", "attempt-x"
        )
        run_identity, backtest_id = _one_run_with_extensions(
            conn, candidate_id=candidate_id, candidate_db_id=candidate_db_id,
            strategy_id=strategy_id, version=17,
            extensions=((INITIAL_SENTINEL, foreign_initial),),
        )
        stored = snapshot_identity_rows(conn, backtest_id)
        exact = snapshot_projection(
            conn, backtest_id,
            association=SnapshotAssociation(
                role=RunRole.INITIAL_IS, stage="winner-revalidation", attempt_identity="attempt-x",
            ),
        )
    finally:
        conn.close()
    assert [(row.role, row.stage, row.attempt_identity) for row in stored] == [
        ("initial_is", "winner-revalidation", "attempt-x")
    ]
    # Readable under ITS OWN declared scope...
    assert exact["available"] is True
    assert exact["identity"]["stage"] == "winner-revalidation"
    assert exact["identity"]["attempt_identity"] == "attempt-x"

    # ...and never served to the initial scope the API actually asks for.
    client = _client(database, tmp_path)
    detail = client.get(f"/final-results-report/{candidate_id}")
    assert detail.status_code == 200
    snapshot = detail.json()["exploratory_is"]["snapshot"]
    assert snapshot["available"] is False
    assert snapshot["unavailable_reason"] == (
        "no_retained_extension_for_the_declared_association"
    )
    assert snapshot["identity"] is None and snapshot["groups"] == []


def _catalogue_candidates(conn: sqlite3.Connection) -> list[tuple[str, int, str]]:
    """The GET-ABLE catalogue candidates: public id, numeric reference, strategy id.

    Only candidates with a completed final evaluation resolve on the detail route, so
    the two the shared-run fixture uses are drawn from THAT set -- the same predicate
    the route itself applies -- rather than from every row in `candidates`.
    """
    found: list[tuple[str, int, str]] = []
    for row in conn.execute(
        "SELECT candidate_id,id,lineage_strategy_id FROM candidates ORDER BY candidate_id"
    ).fetchall():
        public_id = str(row[0])
        if get_final_evaluation(conn, public_id) is None:
            continue
        found.append((public_id, int(row[1]), str(row[2])))
    return found


def _shared_write(
    *, raw: bytes, candidate: str, run_identity: str,
) -> object:
    """One candidate's initial-IS extension for the SHARED canonical run."""
    return build_snapshot_write(
        raw, parse_report_bytes(raw),
        identity=SnapshotIdentity(
            candidate_id=candidate, run_identity=run_identity, stage="in-sample",
            role=RunRole.INITIAL_IS,
        ),
        run_identity=RunIdentity(
            symbol="EURUSD", period="H1", candidate_id=candidate,
            stage="in-sample", window_from="2024-01-01", window_to="2024-03-01",
        ),
        created_at=NOW, evidence_locator="fixture:retained-native-report",
    )


def _bind_shared_canonical_run(
    database: Path, *, extension_written_first: bool = True,
    retain_for_other: bool = True,
) -> dict[str, object]:
    """TWO candidates on ONE canonical run, through the sanctioned dedup path.

    `ingest_report` is idempotent per `run_hash`, and that hash covers the binding,
    the metrics and the ordered deals but NOT the candidate, so the second candidate
    is legitimately bound to the SAME `backtests` row: no SQL is faked and no run
    identity is overwritten. Migration 092 made the extension identity
    candidate-scoped, so EACH candidate can retain its OWN extension for that shared
    run (each with distinct retained bytes); `retain_for_other=False` keeps only the
    first candidate's, which is the "no own extension" state the absent-scope proofs
    need.

    `extension_written_first=False` simply inverts which candidate is ingested first,
    so an extension lands on an ALREADY-shared run -- the same end state reached in the
    other order, with no row deleted or rewritten.
    """
    connection = db.connect(database)
    try:
        (owner_public, owner_db, strategy_id), (other_public, other_db, _) = (
            _catalogue_candidates(connection)[:2]
        )
        version, magic = 21, 990_921
        StrategyRepository(connection).register(
            strategy_id=strategy_id, version=version, magic_number=magic,
            symbol="EURUSD", timeframe="H1", created_at_utc="2020-01-01T00:00:00Z",
        )
        binding = StrategyBinding(strategy_id, version, magic, "EURUSD", "H1")
        raw = _synthetic_report(SHARED_SENTINEL)
        other_raw = _synthetic_report(SHARED_OTHER_SENTINEL)
        report = parse_report_bytes(raw)
        owner_stage = CandidateStageBinding(
            candidate_id=owner_db, stage="in-sample", recorded_at_utc=RECORDED
        )
        other_stage = CandidateStageBinding(
            candidate_id=other_db, stage="in-sample", recorded_at_utc=RECORDED
        )
        # The premise of the shared run, asserted rather than assumed: the canonical
        # hash is context-free, so both candidates hash to ONE run identity.
        assert run_hash(report, binding, owner_stage) == run_hash(report, binding, other_stage)
        run_identity = run_hash(report, binding, owner_stage)
        owner_write = _shared_write(
            raw=raw, candidate=owner_public, run_identity=run_identity
        )
        other_write = (
            _shared_write(raw=other_raw, candidate=other_public, run_identity=run_identity)
            if retain_for_other else None
        )
        ordered = (
            ((owner_stage, owner_write), (other_stage, other_write))
            if extension_written_first
            else ((other_stage, other_write), (owner_stage, owner_write))
        )
        ingested = [
            ingest_report(
                connection, report, binding, ingested_at_utc=RECORDED,
                candidate_stage=stage, snapshot=snapshot,
            )
            for stage, snapshot in ordered
        ]
        assert ingested[0].backtest_id == ingested[1].backtest_id
        assert ingested[1].created is False
        backtest_id = ingested[0].backtest_id
        # The premise, scoped to THESE two candidates: both are bound to ONE run.
        # (The catalogue fixture seeds other runs of its own, so a whole-table count
        # would mean nothing.)
        bindings = {
            str(row[0]): int(row[1])
            for row in connection.execute(
                "SELECT c.candidate_id,cb.backtest_id FROM candidate_backtests cb "
                "JOIN candidates c ON c.id=cb.candidate_id "
                "WHERE cb.stage='in-sample' AND c.candidate_id IN (?,?)",
                (owner_public, other_public),
            )
        }
        rows = int(connection.execute(
            "SELECT COUNT(*) FROM backtest_snapshots WHERE backtest_id=?", (backtest_id,)
        ).fetchone()[0])
        shared = str(connection.execute(
            "SELECT run_hash FROM backtests WHERE id=?", (backtest_id,)
        ).fetchone()[0])
    finally:
        connection.close()
    assert rows == (2 if retain_for_other else 1)
    assert shared == run_identity
    return {
        "backtest_id": backtest_id,
        "bindings": bindings,
        "extension_rows": rows,
        "owner_public_id": owner_public,
        "other_public_id": other_public,
        "shared_run_identity": run_identity,
    }


@pytest.mark.parametrize("extension_written_first", [True, False])
def test_two_candidates_each_read_their_own_snapshot_on_one_shared_run(
    tmp_path: Path, extension_written_first: bool,
) -> None:
    """TWO candidates on ONE canonical run: EACH GET returns ITS OWN extension.

    The run identity covers the binding, the metrics and the ordered deals -- not the
    candidate -- so `ingest_report`'s idempotency legitimately binds two candidates to
    the SAME `backtests` row. Migration 092 scoped the retained-extension identity by
    candidate, so both candidates now retain their OWN evidence on that shared run:
    each GET must return its own public candidate, its own run identity (the same one,
    because the run IS shared), its own context and its own values -- with no trace of
    the other candidate's payload. The insert order of the extensions is varied,
    because neither row order nor `created_at` is authority here.
    """
    database = tmp_path / f"shared-run-{extension_written_first}.db"
    _seed_catalog(database)
    facts = _bind_shared_canonical_run(
        database, extension_written_first=extension_written_first
    )
    owner_public = str(facts["owner_public_id"])
    other_public = str(facts["other_public_id"])
    # The premise, asserted rather than assumed: ONE run, bound to BOTH candidates,
    # carrying TWO candidate-scoped extensions.
    assert facts["bindings"] == {
        owner_public: facts["backtest_id"], other_public: facts["backtest_id"],
    }
    assert int(facts["extension_rows"]) == 2

    client = _client(database, tmp_path)
    owner = client.get(f"/final-results-report/{owner_public}")
    other = client.get(f"/final-results-report/{other_public}")
    assert owner.status_code == 200 and other.status_code == 200
    owned = owner.json()["exploratory_is"]["snapshot"]
    theirs = other.json()["exploratory_is"]["snapshot"]

    for snapshot, candidate, sentinel, foreign in (
        (owned, owner_public, SHARED_SENTINEL, SHARED_OTHER_SENTINEL),
        (theirs, other_public, SHARED_OTHER_SENTINEL, SHARED_SENTINEL),
    ):
        assert snapshot["available"] is True, candidate
        assert snapshot["identity"]["candidate_id"] == candidate
        assert snapshot["identity"]["role"] == "initial_is"
        assert snapshot["identity"]["attempt_identity"] is None
        assert snapshot["identity"]["run_identity"] == facts["shared_run_identity"]
        assert snapshot["evidence"]["persisted_generations"] == 1
        assert snapshot["context"] is not None and snapshot["groups"]
        assert _summary_value(snapshot, "net_profit") == sentinel
        # No trace of the other candidate's evidence crosses over.
        leaked = json.dumps(snapshot)
        assert repr(foreign) not in leaked
        assert repr(sentinel) in leaked

    # Both candidates genuinely share ONE run and ONE run identity.
    assert owned["identity"]["run_identity"] == theirs["identity"]["run_identity"]
    assert owned["identity"]["candidate_id"] != theirs["identity"]["candidate_id"]


def test_the_get_refuses_a_rehashed_payload_that_claims_a_foreign_role(
    tmp_path: Path,
) -> None:
    """The ACTUAL GET applies the same guard as the repository read, on real bytes.

    The owner's retained payload is tampered to claim the SELECTED-IS role and then
    RE-HASHED, so every digest and binding the read path already checks still matches.
    The initial column must still report an honest unavailability -- never a foreign
    role's identity, context or values.
    """
    from tests.test_backtest_snapshot_storage import _tamper_retained_identity

    database = tmp_path / "rehashed-role.db"
    _seed_catalog(database)
    candidate_id, run_identity, backtest_id, _candidate_db_id = _attach_initial_extension(
        database, raw_report(TWO_SLICE_TARGET)
    )
    connection = sqlite3.connect(database)
    try:
        row_id = int(connection.execute(
            "SELECT id FROM backtest_snapshots WHERE backtest_id=?", (backtest_id,)
        ).fetchone()[0])
        assert _tamper_retained_identity(
            connection, row_id, "role", "selected_is"
        ) == "rehashed"
        connection.commit()
    finally:
        connection.close()

    client = _client(database, tmp_path)
    detail = client.get(f"/final-results-report/{candidate_id}")
    assert detail.status_code == 200
    snapshot = detail.json()["exploratory_is"]["snapshot"]
    assert snapshot["available"] is False
    assert snapshot["unavailable_reason"] == (
        "retained_snapshot_payload_disagrees_with_its_persisted_row"
    )
    assert snapshot["identity"] is None
    assert snapshot["context"] is None
    assert snapshot["groups"] == [] and snapshot["panels"] == []
    assert snapshot["summary"]["values"] == []
    leaked = json.dumps(snapshot)
    assert "selected_is" not in leaked
    assert run_identity not in leaked


def test_a_candidate_whose_row_disagrees_with_its_payload_is_unavailable(
    tmp_path: Path,
) -> None:
    """A swapped row is refused instead of serving the payload's foreign claim.

    The retained payload is not authority: if the row's persisted candidate/run
    disagrees with the identity the payload carries, the initial column reports
    unavailable -- for BOTH candidates involved -- rather than handing one of them the
    other's identity, groups or values.
    """
    database = tmp_path / "swapped-row.db"
    _seed_catalog(database)
    # Only the owner retains, so the tampered row is the ONLY row that can match the
    # other candidate's declared scope.
    facts = _bind_shared_canonical_run(database, retain_for_other=False)
    owner_public = str(facts["owner_public_id"])
    other_public = str(facts["other_public_id"])
    connection = sqlite3.connect(database)
    try:
        # Test-owned corruption of a disposable database: the production trigger
        # refuses every UPDATE, which is why it is dropped for this one statement.
        connection.execute("DROP TRIGGER backtest_snapshots_no_update")
        connection.execute(
            "UPDATE backtest_snapshots SET candidate_id=?", (other_public,)
        )
        connection.commit()
    finally:
        connection.close()

    client = _client(database, tmp_path)
    for candidate in (owner_public, other_public):
        response = client.get(f"/final-results-report/{candidate}")
        assert response.status_code == 200
        snapshot = response.json()["exploratory_is"]["snapshot"]
        assert snapshot["available"] is False, candidate
        assert snapshot["identity"] is None, candidate
        assert snapshot["groups"] == [] and snapshot["panels"] == []
        assert snapshot["summary"]["values"] == [], candidate
    # The row's own (corrupted) scope names the disagreement rather than answering.
    response = client.get(f"/final-results-report/{other_public}")
    assert response.json()["exploratory_is"]["snapshot"]["unavailable_reason"] == (
        "retained_snapshot_payload_disagrees_with_its_persisted_row"
    )


def test_the_get_names_the_paired_slice_population_and_labels_it_in_spanish(
    tmp_path: Path,
) -> None:
    """B2 through the ACTUAL API and the narrative page that API serves.

    ONE target operation with two partial closes, plus nine control operations so
    the orphan pass really classifies: the JSON must carry the corrected population
    -- 11 classified slices against 10 completed operations -- and the page must
    label that population in Spanish, so a slice count can never read as a count of
    finished operations.
    """
    database = tmp_path / "paired-api.db"
    _seed_catalog(database)
    candidate_id, run_identity, _backtest_id, _candidate_db_id = _attach_initial_extension(
        database, raw_report(TWO_SLICE_TARGET + control_operations(9))
    )
    client = _client(database, tmp_path)
    response = client.get(f"/final-results-report/{candidate_id}")
    assert response.status_code == 200
    snapshot = response.json()["exploratory_is"]["snapshot"]
    assert snapshot["available"] is True
    assert snapshot["identity"]["run_identity"] == run_identity
    metrics = {
        metric["identifier"]: metric
        for group in snapshot["groups"] for metric in group["metrics"]
    }
    # One target lifecycle plus nine controls: 10 operations, 11 slices.
    assert metrics["completed_trade_count"]["value"] == 10
    assert metrics["paired_slice_count"]["value"] == 11
    # The orphan findings name the SLICE population the classifier measured, and say
    # so in their own meaning rather than in a reader's guess. The exposure pair is
    # measured over the same slices and declares it, but its meaning describes the
    # time in market rather than the sample.
    for identifier in ("orphan_count", "orphan_days", "net_attributed_to_orphans"):
        metric = metrics[identifier]
        assert "slice" in metric["meaning"].casefold(), identifier
    for identifier in ("orphan_count", "orphan_days", "net_attributed_to_orphans",
                       "net_excluding_orphans", "real_exposure_percent"):
        metric = metrics[identifier]
        assert metric["count_basis"] == "paired_net_slices", identifier
        assert metric["sample_basis"] == "paired_net_slices", identifier
        assert metric["sample_size"] == 11, identifier
        assert metric["status"] == "available", identifier
    assert metrics["orphan_count"]["value"] == 0
    assert metrics["orphan_days"]["value"] == 0.0
    assert metrics["net_attributed_to_orphans"]["currency"] == "USD"
    # A resolved policy figure is still not a sample.
    for identifier in ("orphan_threshold_days", "orphan_threshold_median_days"):
        assert metrics[identifier]["count_basis"] == "not_applicable", identifier
        assert metrics[identifier]["sample_size"] is None, identifier

    page = client.get("/reports/final-results/page.js")
    assert page.status_code == 200
    assert "tramos emparejados" in page.text
    assert "operaciones completadas" in page.text


def test_the_get_reports_two_marked_orphans_from_one_lifecycle_with_their_units(
    tmp_path: Path,
) -> None:
    """The POSITIVE B2 counterexample through the ACTUAL GET and the served page.

    ONE target operation partially closed twice (20 and 40 days later) plus nine
    ordinary controls: the UNCHANGED classifier marks TWO orphans -- both target
    slices -- while the candidate still counts ONE completed operation for that
    lifecycle. The GET must therefore carry the CLASSIFICATION SAMPLE (11 paired
    slices) separately from the CLASSIFIED SUBSET (2 marked findings), the per-slice
    duration SUM (60 days) separately from the lifecycle's calendar span (40 days),
    the prorated net and the costs once per leg with their currency, the availability
    reasons, and the group label that names the counting unit.
    """
    database = tmp_path / "orphan-api.db"
    _seed_catalog(database)
    candidate_id, run_identity, _backtest_id, _candidate_db_id = _attach_initial_extension(
        database, raw_report(two_orphan_target())
    )
    client = _client(database, tmp_path)
    response = client.get(f"/final-results-report/{candidate_id}")
    assert response.status_code == 200
    snapshot = response.json()["exploratory_is"]["snapshot"]
    assert snapshot["available"] is True
    assert snapshot["identity"]["run_identity"] == run_identity
    metrics = {
        metric["identifier"]: metric
        for group in snapshot["groups"] for metric in group["metrics"]
    }
    labels = {group["key"]: group["label"] for group in snapshot["groups"]}

    # ONE lifecycle, TWO marked slices, and the sample reported apart from the subset.
    assert metrics["completed_trade_count"]["value"] == 10
    assert metrics["paired_slice_count"]["value"] == 11
    assert metrics["orphan_count"]["value"] == 2
    assert metrics["paired_sample_count"]["value"] == 11
    for identifier in ("orphan_count", "orphan_days", "net_attributed_to_orphans"):
        metric = metrics[identifier]
        assert metric["status"] == "available", identifier
        assert metric["sample_basis"] == "paired_net_slices", identifier
        assert metric["sample_size"] == 11, identifier
        assert metric["reason"] == "reused_rtb_derivation", identifier

    # Units, the duration basis the registered meaning states, and the amounts.
    assert metrics["orphan_count"]["unit"] == "count"
    assert metrics["orphan_days"]["unit"] == "days"
    assert metrics["orphan_days"]["value"] == pytest.approx(60.0)
    assert "summed per slice" in metrics["orphan_days"]["meaning"]
    assert "calendar union" in metrics["orphan_days"]["meaning"]
    assert metrics["net_attributed_to_orphans"]["unit"] == "account_currency"
    assert metrics["net_attributed_to_orphans"]["currency"] == "USD"
    assert metrics["net_attributed_to_orphans"]["value"] == pytest.approx(15.5)
    assert metrics["net_excluding_orphans"]["value"] == pytest.approx(63.0)
    assert metrics["net_excluding_orphans"]["currency"] == "USD"

    # Costs land once per leg, and the marked slices leave real below nominal.
    assert metrics["recorded_commission_total"]["value"] == pytest.approx(-21.0)
    assert metrics["recorded_swap_total"]["value"] == pytest.approx(-10.5)
    assert metrics["recorded_cost_total"]["value"] == pytest.approx(-31.5)
    assert metrics["recorded_cost_total"]["currency"] == "USD"
    assert metrics["real_exposure_percent"]["value"] < (
        metrics["nominal_exposure_percent"]["value"]
    )

    # The group label names the counting unit rather than a lifecycle, and the BASIC
    # narrative page the API serves labels the paired-slice population in Spanish.
    assert labels["closing"] == "Estadística por deal de cierre (bruto)"
    assert "operación cerrada" not in labels["closing"].casefold()
    assert "tramo" in labels["paired"].casefold()
    page = client.get("/reports/final-results/page.js")
    assert page.status_code == 200
    assert "tramos emparejados" in page.text
    assert "operaciones completadas" in page.text
    assert "Días" in page.text
