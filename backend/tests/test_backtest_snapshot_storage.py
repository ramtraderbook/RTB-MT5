"""Durable extension storage: migration, atomicity, replay, races and honesty.

Everything here runs against temporary on-disk or in-memory databases created by
the sanctioned migration path. No campaign, terminal, tester process or production
database is touched, and every fixture is synthetic or captured evidence.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
import threading
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from rtb.backtest_snapshot_analysis import depends_on_paired_attribution
from rtb.backtest_snapshot_contract import (
    METRIC_DEFINITIONS,
    RICH_METRIC_DEFINITIONS,
    Availability,
    BacktestSnapshot,
    EvidenceFact,
    RichAnalysis,
    RunContext,
    RunRole,
    SnapshotIdentity,
    rich_content_sha256,
    snapshot_content_sha256,
)
from rtb.native_report import parse_report_bytes
from rtb.reporting.models import RunIdentity
from rtb.storage import db
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.backtest_snapshot_service import build_snapshot_write
from rtb.storage.backtest_snapshots import (
    SnapshotAssociation,
    SnapshotConflictError,
    SnapshotEvidenceError,
    SnapshotWrite,
    display_groups,
    record_snapshot,
    snapshot_identity_rows,
    snapshot_projection,
    validate_display_groups,
)
from rtb.storage.ingest import CandidateStageBinding, StrategyBinding, ingest_report, run_hash
from rtb.storage.repositories import StrategyRepository
from rtb.storage.schema import (
    _MIGRATION_091_BACKTEST_SNAPSHOTS,
    _MIGRATION_092_SNAPSHOT_CANDIDATE_IDENTITY,
    _script_sha256,
    apply_migrations,
    current_version,
    latest_version,
)
from tests.test_api_final_results import _campaign, _candidate
from tests.test_backtest_snapshot import (
    TWO_SLICE_TARGET,
    control_operations,
    deal,
    raw_report,
    two_orphan_target,
)

NOW = datetime(2026, 9, 30, 12, 0, tzinfo=UTC)
RECORDED = "2026-09-30T12:00:00Z"
SYMBOL, TIMEFRAME = "EURUSD", "H1"
TWO_DEALS = raw_report((deal(2, "in"), deal(3, "out")))
NO_DEALS = raw_report()


@dataclasses.dataclass(frozen=True)
class _Run:
    conn: sqlite3.Connection
    binding: StrategyBinding
    stage: CandidateStageBinding
    candidate_id: str
    candidate_db_id: int


def _open(tmp_path: Path) -> sqlite3.Connection:
    return db.connect(tmp_path / "snapshots.db")


def _run(conn: sqlite3.Connection, *, suffix: str = "u2", stage: str = "in-sample") -> _Run:
    strategy = StrategyRepository(conn).register(
        strategy_id=f"strategy-{suffix}", version=1, magic_number=950_001,
        symbol=SYMBOL, timeframe=TIMEFRAME, created_at_utc="2020-01-01T00:00:00Z",
    )
    campaign = _campaign(conn, suffix)
    candidate = _candidate(conn, campaign.id, suffix, lineage_strategy_id=strategy.strategy_id)
    return _Run(
        conn=conn,
        binding=StrategyBinding(strategy.strategy_id, 1, 950_001, SYMBOL, TIMEFRAME),
        stage=CandidateStageBinding(
            candidate_id=candidate.id, stage=stage, recorded_at_utc=RECORDED
        ),
        candidate_id=candidate.candidate_id,
        candidate_db_id=candidate.id,
    )


def _write(
    run: _Run,
    raw: bytes,
    *,
    role: RunRole = RunRole.INITIAL_IS,
    attempt: str | None = None,
    stage: str = "in-sample",
    created_at: datetime = NOW,
    configured_start: str | None = None,
    orphan_policy: object | None = None,
    run_identity: str | None = None,
    candidate_id: str | None = None,
) -> SnapshotWrite:
    context = RunContext()
    if configured_start is not None:
        context = RunContext(configured_start=EvidenceFact(
            value=configured_start, status=Availability.AVAILABLE,
            reason="declared_campaign_window_start", source_ref="campaign:fixture#train_window",
        ))
    report = parse_report_bytes(raw)
    return build_snapshot_write(
        raw,
        report,
        identity=SnapshotIdentity(
            candidate_id=candidate_id or run.candidate_id,
            run_identity=run_identity or run_hash(report, run.binding, run.stage),
            stage=stage,
            role=role,
            attempt_identity=attempt,
        ),
        run_identity=RunIdentity(
            symbol=SYMBOL, period=TIMEFRAME, candidate_id=run.candidate_id, stage=stage,
            window_from="2024-01-01", window_to="2024-03-01",
        ),
        created_at=created_at,
        evidence_locator="fixture:retained-native-report",
        context=context,
        orphan_policy=orphan_policy,  # type: ignore[arg-type]
    )


def _ingest(run: _Run, raw: bytes, *, snapshot: SnapshotWrite | None = None,
            stage: str = "in-sample"):
    return ingest_report(
        run.conn, parse_report_bytes(raw), run.binding, ingested_at_utc=RECORDED,
        candidate_stage=CandidateStageBinding(
            candidate_id=run.candidate_db_id, stage=stage, recorded_at_utc=RECORDED
        ),
        snapshot=snapshot,
    )


def _metrics(projection: dict) -> dict[str, dict]:
    return {
        metric["identifier"]: metric
        for group in projection["groups"] for metric in group["metrics"]
    }


# --------------------------------------------------------------------------- #
# Migration shape
# --------------------------------------------------------------------------- #


def test_migration_092_is_the_latest_and_attests_on_a_clean_database() -> None:
    """The rebuilt identity is the LATEST schema, attested, with no scaffolding left.

    092 rebuilds `backtest_snapshots` so its identity is candidate-scoped. The table,
    its constraints, its three write-once guards and the 091 ledger row must all
    survive exactly, and the rebuild must leave no temporary object behind.
    """
    conn = sqlite3.connect(":memory:")
    try:
        apply_migrations(conn)
        assert latest_version() >= 92
        assert current_version(conn) == latest_version()
        assert verify_migration_attestation(conn).verdict == "verified"
        objects = {
            (row[0], row[1]) for row in conn.execute(
                "SELECT type, name FROM sqlite_master WHERE name LIKE 'backtest_snapshots%'"
            )
        }
        assert ("table", "backtest_snapshots") in objects
        # The rebuild's own working name is GONE (no table, no index, no trigger).
        assert not [row for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE name LIKE '%_v92%'"
        )]
        # The identity gained the CANDIDATE as its leading column.
        table_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='backtest_snapshots'"
        ).fetchone()[0]
        assert (
            "UNIQUE (candidate_id, backtest_id, stage, attempt_identity, role, "
            "schema_version," in table_sql
        )
        unique = [row for row in conn.execute("PRAGMA index_list(backtest_snapshots)") if row[2]]
        assert len(unique) == 1
        assert [row[2] for row in conn.execute(f'PRAGMA index_info("{unique[0][1]}")')] == [
            "candidate_id", "backtest_id", "stage", "attempt_identity", "role",
            "schema_version", "calculation_version", "rich_calculation_version",
        ]
        assert ("trigger", "backtest_snapshots_no_update") in objects
        assert ("trigger", "backtest_snapshots_no_delete") in objects
        assert ("trigger", "backtest_snapshots_no_reinsert") in objects
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        # The ledger is APPENDED to, never rewritten: 091 keeps its row and its
        # script hash, and 092 records its own executed row.
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=91"
        ).fetchone() == ("executed",)
        assert conn.execute(
            "SELECT script_sha256 FROM schema_migrations WHERE version=91"
        ).fetchone()[0] == _script_sha256(_MIGRATION_091_BACKTEST_SNAPSHOTS)
        recorded = conn.execute(
            "SELECT source,length(script_sha256),length(schema_sha256) "
            "FROM schema_migrations WHERE version=92"
        ).fetchone()
        assert recorded == ("executed", 64, 64)
        assert conn.execute(
            "SELECT script_sha256 FROM schema_migrations WHERE version=92"
        ).fetchone()[0] == _script_sha256(_MIGRATION_092_SNAPSHOT_CANDIDATE_IDENTITY)
    finally:
        conn.close()


def test_extension_columns_are_the_documented_ones() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        apply_migrations(conn)
        columns = {
            row[1]: row[2] for row in conn.execute("PRAGMA table_info(backtest_snapshots)")
        }
        assert columns == {
            "id": "INTEGER", "backtest_id": "INTEGER", "candidate_id": "TEXT",
            "run_identity": "TEXT", "stage": "TEXT", "attempt_identity": "TEXT",
            "role": "TEXT", "schema_version": "INTEGER", "calculation_version": "TEXT",
            "rich_calculation_version": "TEXT", "report_sha256": "TEXT",
            "snapshot_content_sha256": "TEXT", "rich_content_sha256": "TEXT",
            "raw_report": "BLOB", "evidence_locator": "TEXT", "snapshot_json": "TEXT",
            "rich_json": "TEXT", "snapshot_created_at_utc": "TEXT", "recorded_at_utc": "TEXT",
        }
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# Atomic association, replay and conflicts
# --------------------------------------------------------------------------- #


def test_extension_commits_with_the_run_and_survives_reopen(tmp_path: Path) -> None:
    path = tmp_path / "snapshots.db"
    conn = db.connect(path)
    run = _run(conn)
    result = _ingest(run, TWO_DEALS, snapshot=_write(run, TWO_DEALS))
    assert result.created is True
    rows = snapshot_identity_rows(run.conn, result.backtest_id)
    assert len(rows) == 1
    assert rows[0].raw_report == TWO_DEALS
    assert rows[0].report_sha256 == hashlib.sha256(TWO_DEALS).hexdigest()
    stored_hash = conn.execute(
        "SELECT run_hash FROM backtests WHERE id=?", (result.backtest_id,)
    ).fetchone()[0]
    conn.close()

    reopened = db.connect(path)
    try:
        rows = snapshot_identity_rows(reopened, result.backtest_id)
        assert len(rows) == 1
        assert rows[0].raw_report == TWO_DEALS
        assert rows[0].role == "initial_is"
        assert rows[0].stage == "in-sample"
        assert rows[0].attempt_identity is None
        assert rows[0].schema_version == 1
        assert rows[0].calculation_version == "backtest-snapshot-v1"
        assert rows[0].rich_calculation_version == "backtest-rich-v1"
        projection = snapshot_projection(reopened, result.backtest_id)
        assert projection["available"] is True
        assert projection["identity"]["run_identity"] == stored_hash
        assert projection["identity"]["candidate_id"] == run.candidate_id
        assert projection["evidence"]["raw_report_byte_length"] == len(TWO_DEALS)
        assert projection["evidence"]["raw_report_sha256"] == rows[0].report_sha256
    finally:
        reopened.close()


def test_projection_refuses_rich_payload_digest_mismatch_after_trigger_bypass(
    tmp_path: Path,
) -> None:
    conn = _open(tmp_path)
    run = _run(conn, suffix="rich-integrity")
    result = _ingest(run, TWO_DEALS, snapshot=_write(run, TWO_DEALS))
    row_id = snapshot_identity_rows(conn, result.backtest_id)[0].id
    before = snapshot_projection(conn, result.backtest_id)
    assert before["available"] is True
    rich = json.loads(conn.execute(
        "SELECT rich_json FROM backtest_snapshots WHERE id=?", (row_id,)
    ).fetchone()[0])
    rich["metrics"][0]["value"] = 999999
    payload = json.dumps(rich, sort_keys=True, separators=(",", ":"))
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("UPDATE backtest_snapshots SET rich_json=? WHERE id=?", (payload, row_id))
    conn.execute("DROP TRIGGER backtest_snapshots_no_update")
    conn.execute("UPDATE backtest_snapshots SET rich_json=? WHERE id=?", (payload, row_id))
    conn.commit()
    after = snapshot_projection(conn, result.backtest_id)
    assert after["available"] is False
    assert after["unavailable_reason"] == "persisted_rich_content_digest_mismatch"
    values = [
        metric.get("value") for group in after["groups"] for metric in group["metrics"]
    ]
    assert 999999 not in values
    conn.close()


def test_projection_snapshot_digest_mismatch_remains_unavailable(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    run = _run(conn, suffix="snapshot-integrity")
    result = _ingest(run, TWO_DEALS, snapshot=_write(run, TWO_DEALS))
    row_id = snapshot_identity_rows(conn, result.backtest_id)[0].id
    snapshot = json.loads(conn.execute(
        "SELECT snapshot_json FROM backtest_snapshots WHERE id=?", (row_id,)
    ).fetchone()[0])
    snapshot["metrics"][0]["value"] = 999999
    payload = json.dumps(snapshot, sort_keys=True, separators=(",", ":"))
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("UPDATE backtest_snapshots SET snapshot_json=? WHERE id=?", (payload, row_id))
    conn.execute("DROP TRIGGER backtest_snapshots_no_update")
    conn.execute("UPDATE backtest_snapshots SET snapshot_json=? WHERE id=?", (payload, row_id))
    conn.commit()
    after = snapshot_projection(conn, result.backtest_id)
    assert after["available"] is False
    assert after["unavailable_reason"] == "persisted_snapshot_content_digest_mismatch"
    conn.close()


def test_identical_replay_is_a_no_op_that_preserves_the_first_creation(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    run = _run(conn)
    first = _ingest(run, TWO_DEALS, snapshot=_write(run, TWO_DEALS))
    original = snapshot_identity_rows(run.conn, first.backtest_id)[0]
    # The SAME evidence replayed with a different creation timestamp (a resumed or
    # retried dispatch) must be recognized as the same evidence, never refused.
    replay = _write(run, TWO_DEALS, created_at=NOW + timedelta(hours=3))
    again = _ingest(run, TWO_DEALS, snapshot=replay)
    assert again.created is False
    assert again.backtest_id == first.backtest_id
    rows = snapshot_identity_rows(run.conn, first.backtest_id)
    assert len(rows) == 1
    assert rows[0].snapshot_created_at_utc == original.snapshot_created_at_utc
    assert rows[0].recorded_at_utc == original.recorded_at_utc
    assert rows[0].raw_report == TWO_DEALS


def test_conflicting_replay_for_the_same_identity_is_refused(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    run = _run(conn)
    first = _ingest(run, TWO_DEALS, snapshot=_write(run, TWO_DEALS))
    conflicting = _write(run, TWO_DEALS, configured_start="2024-01-01T00:00:00Z")
    with pytest.raises(SnapshotConflictError):
        record_snapshot(
            conn, backtest_id=first.backtest_id, candidate_db_id=run.candidate_db_id,
            recorded_at_utc=RECORDED, write=conflicting, expected_stage="in-sample",
        )
    rows = snapshot_identity_rows(conn, first.backtest_id)
    assert len(rows) == 1
    stored = json.loads(conn.execute(
        "SELECT snapshot_json FROM backtest_snapshots WHERE id=?", (rows[0].id,)
    ).fetchone()[0])
    assert stored["context"]["configured_start"]["status"] == "unavailable"


def test_every_role_identity_coexists_for_one_run(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, TWO_DEALS)
    created = []
    for role, attempt in (
        (RunRole.INITIAL_IS, None),
        (RunRole.SELECTED_IS, "attempt-7"),
        (RunRole.FINAL_OOS, "attempt-9"),
    ):
        record, is_new = record_snapshot(
            conn, backtest_id=result.backtest_id, candidate_db_id=run.candidate_db_id,
            recorded_at_utc=RECORDED, write=_write(run, TWO_DEALS, role=role, attempt=attempt),
            expected_stage="in-sample",
        )
        assert is_new is True
        created.append(record.role)
    assert created == ["initial_is", "selected_is", "final_oos"]
    assert len(snapshot_identity_rows(conn, result.backtest_id)) == 3


# --------------------------------------------------------------------------- #
# A scoped read: one run may hold several associations, so scope is DECLARED
# --------------------------------------------------------------------------- #

# The columns a version-bumped copy of a row keeps, so the copy differs ONLY in
# the three version fields the repository classifies before it reads a payload.
_COPIED_COLUMNS = (
    "backtest_id,candidate_id,run_identity,stage,attempt_identity,role,report_sha256,"
    "snapshot_content_sha256,rich_content_sha256,raw_report,evidence_locator,"
    "snapshot_json,rich_json,snapshot_created_at_utc,recorded_at_utc"
)


def _copy_with_versions(
    conn: sqlite3.Connection, row_id: int, *,
    stage: str | None = None,
    schema_version: int = 2,
    calculation_version: str = "backtest-snapshot-v2",
    rich_calculation_version: str = "backtest-rich-v2",
) -> int:
    """Store a second, NEWER generation of one association under other versions.

    Inserted directly because the sanctioned writer validates payloads against the
    versions THIS build declares; the read path's own classification of an
    unsupported version is what this fixture exercises. The copied payload is
    verbatim, so only the version columns differ (and `stage`, when the caller needs
    the copy to occupy a scope of its own).
    """
    names = _COPIED_COLUMNS.split(",")
    values = dict(zip(
        names,
        conn.execute(
            f"SELECT {_COPIED_COLUMNS} FROM backtest_snapshots WHERE id=?", (row_id,)
        ).fetchone(),
        strict=True,
    ))
    if stage is not None:
        values["stage"] = stage
    columns = ",".join(values)
    placeholders = ",".join("?" * len(values))
    cursor = conn.execute(
        "INSERT INTO backtest_snapshots (schema_version,calculation_version,"
        f"rich_calculation_version,{columns}) VALUES (?,?,?,{placeholders})",
        (schema_version, calculation_version, rich_calculation_version, *values.values()),
    )
    return int(cursor.lastrowid)


def _role_association(role: RunRole, *, stage: str = "in-sample",
                      attempt: str | None = None) -> SnapshotAssociation:
    return SnapshotAssociation(role=role, stage=stage, attempt_identity=attempt)


def test_a_scoped_read_returns_only_the_declared_role_whatever_the_insert_order(
    tmp_path: Path,
) -> None:
    """The declared scope is honoured exactly, so a newer foreign role cannot win.

    ONE canonical run carries all three roles; the scoped read is asked for the
    initial association while the selected and final rows are NEWER (higher ids and
    a later `recorded_at_utc`). The initial answer must be the initial row in BOTH
    orders, and the unscoped read must refuse rather than pick the newest.
    """
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, TWO_DEALS, snapshot=_write(run, TWO_DEALS))
    initial = snapshot_identity_rows(conn, result.backtest_id)[0]
    # A NEWER foreign role on the same run, carrying DIFFERENT retained bytes (so the
    # scoped answer can be proved to come from the initial row) and a later
    # recorded timestamp.
    foreign = raw_report((deal(2, "in"), deal(3, "out"), deal(4, "in"), deal(5, "out")))
    for role, attempt in ((RunRole.SELECTED_IS, "attempt-7"), (RunRole.FINAL_OOS, "attempt-9")):
        record_snapshot(
            conn, backtest_id=result.backtest_id, candidate_db_id=run.candidate_db_id,
            recorded_at_utc="2026-10-01T00:00:00Z",
            write=_write(run, foreign, role=role, attempt=attempt,
                         run_identity=initial.run_identity),
            expected_stage="in-sample",
        )
    rows = snapshot_identity_rows(conn, result.backtest_id)
    assert [row.role for row in rows] == ["final_oos", "selected_is", "initial_is"]
    assert rows[0].id > initial.id
    assert len({row.report_sha256 for row in rows}) == 2

    scoped = snapshot_projection(
        conn, result.backtest_id, association=_role_association(RunRole.INITIAL_IS)
    )
    assert scoped["available"] is True
    assert scoped["identity"]["role"] == "initial_is"
    assert scoped["identity"]["attempt_identity"] is None
    assert scoped["evidence"]["report_sha256"] == initial.report_sha256
    assert scoped["evidence"]["persisted_generations"] == 1

    # Every scoped read returns ITS OWN role, never the newest row.
    for role, attempt in ((RunRole.SELECTED_IS, "attempt-7"), (RunRole.FINAL_OOS, "attempt-9")):
        other = snapshot_projection(
            conn, result.backtest_id, association=_role_association(role, attempt=attempt)
        )
        assert other["available"] is True
        assert other["identity"]["role"] == role.value
        assert other["identity"]["attempt_identity"] == attempt

    # Unscoped, the question "the extension of this run" is not determined.
    unscoped = snapshot_projection(conn, result.backtest_id)
    assert unscoped["available"] is False
    assert unscoped["unavailable_reason"] == (
        "several_retained_extensions_share_this_run_declare_the_association"
    )
    assert unscoped["identity"] is None and unscoped["groups"] == []


def test_a_run_carrying_only_foreign_roles_is_absent_for_the_initial_scope(
    tmp_path: Path,
) -> None:
    """A foreign role is never substituted for a missing initial extension."""
    conn = _open(tmp_path)
    run = _run(conn)
    # The run exists with no extension at all, then carries ONE foreign role.
    result = _ingest(run, TWO_DEALS)
    assert snapshot_identity_rows(conn, result.backtest_id) == ()
    record_snapshot(
        conn, backtest_id=result.backtest_id, candidate_db_id=run.candidate_db_id,
        recorded_at_utc=RECORDED,
        write=_write(run, TWO_DEALS, role=RunRole.SELECTED_IS, attempt="attempt-7"),
        expected_stage="in-sample",
    )
    assert [item.role for item in snapshot_identity_rows(conn, result.backtest_id)] == [
        "selected_is"
    ]

    absent = snapshot_projection(
        conn, result.backtest_id, association=_role_association(RunRole.INITIAL_IS)
    )
    assert absent["available"] is False
    assert absent["unavailable_reason"] == (
        "no_retained_extension_for_the_declared_association"
    )
    assert absent["identity"] is None and absent["evidence"] is None
    assert absent["groups"] == [] and absent["panels"] == []
    assert absent["summary"]["available"] is False

    # The foreign role is still readable UNDER ITS OWN declared scope.
    foreign = snapshot_projection(
        conn, result.backtest_id,
        association=_role_association(RunRole.SELECTED_IS, stage="in-sample", attempt="attempt-7"),
    )
    assert foreign["available"] is True
    assert foreign["identity"]["role"] == "selected_is"


def test_a_foreign_stage_or_attempt_does_not_satisfy_the_initial_scope(tmp_path: Path) -> None:
    """Role alone is not enough: the declared stage and attempt are compared too."""
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, TWO_DEALS)
    # An INITIAL-role row whose stage and attempt are NOT the initial producer's.
    record_snapshot(
        conn, backtest_id=result.backtest_id, candidate_db_id=run.candidate_db_id,
        recorded_at_utc=RECORDED,
        write=_write(run, TWO_DEALS, role=RunRole.INITIAL_IS, attempt="attempt-x"),
        expected_stage="in-sample",
    )

    initial = snapshot_projection(
        conn, result.backtest_id, association=_role_association(RunRole.INITIAL_IS)
    )
    assert initial["available"] is False
    assert initial["unavailable_reason"] == (
        "no_retained_extension_for_the_declared_association"
    )
    exact = snapshot_projection(
        conn, result.backtest_id,
        association=_role_association(RunRole.INITIAL_IS, attempt="attempt-x"),
    )
    assert exact["available"] is True
    assert exact["identity"]["attempt_identity"] == "attempt-x"
    # A stage the run does not carry under this role is equally absent.
    foreign_stage = snapshot_projection(
        conn, result.backtest_id,
        association=_role_association(RunRole.INITIAL_IS, stage="out-of-sample"),
    )
    assert foreign_stage["available"] is False
    assert foreign_stage["identity"] is None


def test_an_unsupported_or_ambiguous_extension_version_is_not_read_as_the_newest(
    tmp_path: Path,
) -> None:
    """A newer schema/calculation version is reported, never silently chosen."""
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, TWO_DEALS, snapshot=_write(run, TWO_DEALS))
    supported = snapshot_identity_rows(conn, result.backtest_id)[0]
    association = _role_association(RunRole.INITIAL_IS)
    assert snapshot_projection(
        conn, result.backtest_id, association=association
    )["available"] is True

    # A NEWER generation of the SAME association under versions this build does not
    # declare: the scope becomes ambiguous rather than resolving to either row.
    newer = _copy_with_versions(conn, supported.id)
    assert newer > supported.id
    ambiguous = snapshot_projection(conn, result.backtest_id, association=association)
    assert ambiguous["available"] is False
    assert ambiguous["unavailable_reason"] == (
        "several_retained_extension_versions_match_the_declared_association"
    )
    assert ambiguous["identity"] is None

    # A scope whose ONLY member is an unsupported version names the version rather
    # than pretending the extension is missing or readable.
    _copy_with_versions(conn, supported.id, stage="out-of-sample")
    unsupported = snapshot_projection(
        conn, result.backtest_id,
        association=_role_association(RunRole.INITIAL_IS, stage="out-of-sample"),
    )
    assert unsupported["available"] is False
    assert unsupported["unavailable_reason"] == (
        "retained_extension_version_is_unsupported_by_this_build"
    )
    assert unsupported["evidence"] is None and unsupported["groups"] == []
    # The unsupported row really is the NEWEST one on the run, so the refusal is a
    # decision about a readable row rather than an artefact of nothing matching.
    rows = snapshot_identity_rows(conn, result.backtest_id)
    assert rows[0].schema_version == 2
    assert {row.schema_version for row in rows} == {1, 2}


def test_absent_attempt_is_a_real_identity_not_a_second_null_slot(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, TWO_DEALS, snapshot=_write(run, TWO_DEALS))
    # Same run/stage/role/version with an ABSENT attempt: identical evidence, so the
    # replay is a no-op rather than a second row (NULLs are distinct in SQLite's own
    # UNIQUE, which is why the index coalesces the column).
    again = record_snapshot(
        conn, backtest_id=result.backtest_id, candidate_db_id=run.candidate_db_id,
        recorded_at_utc=RECORDED, write=_write(run, TWO_DEALS), expected_stage="in-sample",
    )
    assert again[1] is False
    assert len(snapshot_identity_rows(conn, result.backtest_id)) == 1
    other = record_snapshot(
        conn, backtest_id=result.backtest_id, candidate_db_id=run.candidate_db_id,
        recorded_at_utc=RECORDED, write=_write(run, TWO_DEALS, attempt="attempt-2"),
        expected_stage="in-sample",
    )
    assert other[1] is True
    assert len(snapshot_identity_rows(conn, result.backtest_id)) == 2


def test_a_stage_mismatch_between_snapshot_and_association_is_refused(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, TWO_DEALS)
    with pytest.raises(SnapshotEvidenceError):
        record_snapshot(
            conn, backtest_id=result.backtest_id, candidate_db_id=run.candidate_db_id,
            recorded_at_utc=RECORDED, write=_write(run, TWO_DEALS, stage="out-of-sample"),
            expected_stage="in-sample",
        )


# --------------------------------------------------------------------------- #
# Refusals, rollback and honesty
# --------------------------------------------------------------------------- #


def test_evidence_mismatch_is_refused_before_any_row_is_written(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, TWO_DEALS)
    good = _write(run, TWO_DEALS)
    cases = (
        dataclasses.replace(good, raw_report=TWO_DEALS + b" "),
        dataclasses.replace(good, candidate_id="candidate-somebody-else"),
        dataclasses.replace(
            good,
            rich_json=good.rich_json.replace(
                snapshot_content_sha256(BacktestSnapshot.model_validate_json(good.snapshot_json)),
                "0" * 64,
            ),
        ),
        dataclasses.replace(good, raw_report=b""),
    )
    for candidate in cases:
        with pytest.raises(SnapshotEvidenceError):
            record_snapshot(
                conn, backtest_id=result.backtest_id, candidate_db_id=run.candidate_db_id,
                recorded_at_utc=RECORDED, write=candidate,
            )
    assert snapshot_identity_rows(conn, result.backtest_id) == ()


def test_a_different_run_identity_cannot_be_attached_to_this_backtest(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    run = _run(conn)
    first = _ingest(run, TWO_DEALS)
    # A second run for the SAME candidate must use a different stage, because the
    # candidate/stage association is itself write-once.
    second = _ingest(run, raw_report((deal(4, "in"), deal(5, "out"))),
                     stage="out-of-sample")
    assert second.backtest_id != first.backtest_id
    with pytest.raises(SnapshotEvidenceError):
        record_snapshot(
            conn, backtest_id=second.backtest_id, candidate_db_id=run.candidate_db_id,
            recorded_at_utc=RECORDED, write=_write(run, TWO_DEALS),
        )


def test_extension_failure_rolls_back_the_run_and_its_deals(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    run = _run(conn)
    good = _write(run, TWO_DEALS)
    broken = dataclasses.replace(good, rich_json="{not json")
    with pytest.raises(SnapshotEvidenceError):
        _ingest(run, TWO_DEALS, snapshot=broken)
    for table in ("backtests", "deals", "backtest_openings", "backtest_snapshots",
                  "candidate_backtests"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,), table
    # The run's own state is honest, so a corrected retry succeeds.
    retried = _ingest(run, TWO_DEALS, snapshot=good)
    assert retried.created is True
    assert conn.execute("SELECT COUNT(*) FROM backtest_snapshots").fetchone() == (1,)


def test_extension_requires_its_candidate_stage_association(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    run = _run(conn)
    with pytest.raises(ValueError, match="candidate stage association"):
        ingest_report(
            conn, parse_report_bytes(TWO_DEALS), run.binding, ingested_at_utc=RECORDED,
            snapshot=_write(run, TWO_DEALS),
        )
    assert conn.execute("SELECT COUNT(*) FROM backtests").fetchone() == (0,)


def test_extension_is_write_once_and_append_only(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, TWO_DEALS, snapshot=_write(run, TWO_DEALS))
    row = snapshot_identity_rows(conn, result.backtest_id)[0]
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE backtest_snapshots SET evidence_locator='x' WHERE id=?", (row.id,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM backtest_snapshots WHERE id=?", (row.id,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT OR REPLACE INTO backtest_snapshots SELECT * FROM backtest_snapshots "
            "WHERE id=?", (row.id,),
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO backtest_snapshots SELECT * FROM backtest_snapshots")
    # The DOMAIN arm of the same guard: a REPLACE that collides on the candidate-scoped
    # identity while carrying a DIFFERENT rowid.
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT OR REPLACE INTO backtest_snapshots SELECT id+1000, backtest_id, "
            "candidate_id, run_identity, stage, attempt_identity, role, schema_version, "
            "calculation_version, rich_calculation_version, report_sha256, "
            "snapshot_content_sha256, rich_content_sha256, raw_report, evidence_locator, "
            "snapshot_json, rich_json, snapshot_created_at_utc, recorded_at_utc "
            "FROM backtest_snapshots WHERE id=?", (row.id,),
        )
    # A planted NON-POSITIVE rowid is refused, and the refusals above leave nothing
    # behind: a later legitimate insert still works (the 028 class of outage is
    # impossible here).
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO backtest_snapshots SELECT -1, backtest_id, candidate_id, "
            "run_identity, stage, attempt_identity, role, schema_version, "
            "calculation_version, rich_calculation_version, report_sha256, "
            "snapshot_content_sha256, rich_content_sha256, raw_report, evidence_locator, "
            "snapshot_json, rich_json, snapshot_created_at_utc, recorded_at_utc "
            "FROM backtest_snapshots WHERE id=?", (row.id,),
        )
    other_raw = raw_report((deal(2, "in"), deal(3, "out"), deal(4, "in"), deal(5, "out")))
    campaign_db_id = int(conn.execute(
        "SELECT campaign_id FROM candidates WHERE id=?", (run.candidate_db_id,)
    ).fetchone()[0])
    other = _candidate(conn, campaign_db_id, "guard-other",
                       lineage_strategy_id=run.binding.strategy_id)
    record_snapshot(
        conn, backtest_id=result.backtest_id, candidate_db_id=other.id,
        recorded_at_utc=RECORDED,
        write=_write(run, other_raw, run_identity=row.run_identity,
                     role=RunRole.INITIAL_IS, candidate_id=other.candidate_id),
        expected_stage="in-sample",
    )
    assert len(snapshot_identity_rows(conn, result.backtest_id)) == 2


def test_legacy_run_without_the_extension_is_explicit_and_unbackfilled(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, TWO_DEALS)
    assert snapshot_identity_rows(conn, result.backtest_id) == ()
    projection = snapshot_projection(conn, result.backtest_id)
    assert projection["available"] is False
    assert projection["unavailable_reason"] == "no_retained_extension_for_this_run"
    assert projection["unavailable_detail"] == "legacy_run_without_the_additive_extension"
    assert projection["groups"] == [] and projection["panels"] == []
    assert conn.execute("SELECT COUNT(*) FROM backtest_snapshots").fetchone() == (0,)


# --------------------------------------------------------------------------- #
# Evidence content and honest edge cases
# --------------------------------------------------------------------------- #


def test_retained_raw_bytes_are_the_exact_dispatch_bytes(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, TWO_DEALS, snapshot=_write(run, TWO_DEALS))
    row = snapshot_identity_rows(conn, result.backtest_id)[0]
    assert row.raw_report == TWO_DEALS
    assert row.report_sha256 == hashlib.sha256(TWO_DEALS).hexdigest()
    assert parse_report_bytes(row.raw_report).deals == parse_report_bytes(TWO_DEALS).deals
    assert row.evidence_locator == "fixture:retained-native-report"


def test_no_trades_run_still_retains_provenance_and_true_zeros(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, NO_DEALS, snapshot=_write(run, NO_DEALS))
    projection = snapshot_projection(conn, result.backtest_id)
    assert projection["available"] is True
    metrics = _metrics(projection)
    for identifier in ("completed_trade_count", "incomplete_trade_count", "paired_slice_count"):
        assert metrics[identifier]["value"] == 0
        assert metrics[identifier]["status"] == "available"
    assert metrics["paired_sample_count"]["status"] == "unavailable"
    assert metrics["paired_sample_count"]["reason"] == "no_paired_slices_attributed"
    assert metrics["initial_deposit"]["value"] == 10000
    assert metrics["initial_deposit"]["status"] == "available"
    # The report declares no trading rows, so the observed endpoints are explicitly
    # not applicable rather than an invented date.
    assert projection["context"]["observed_start"]["status"] == "not_applicable"


def test_partial_closes_count_one_operation_while_slice_statistics_stay_distinct(
    tmp_path: Path,
) -> None:
    raw = raw_report((deal(2, "in"), deal(3, "out", 0.4), deal(4, "out", 0.6)))
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, raw, snapshot=_write(run, raw))
    metrics = _metrics(snapshot_projection(conn, result.backtest_id))
    assert metrics["completed_trade_count"]["value"] == 1
    assert metrics["native_total_deals"]["value"] == 3
    assert metrics["paired_slice_count"]["value"] == 2
    assert metrics["trade_count"]["count_basis"] == "closing_deal_rows"
    assert metrics["paired_sample_count"]["count_basis"] == "paired_net_slices"
    assert metrics["paired_sample_count"]["sample_size"] == 2
    assert metrics["trade_count"]["sample_size"] == 2
    assert metrics["completed_trade_count"]["sample_basis"] == "source_deal_rows"
    # The orphan findings name the SLICE population even while the pass refuses to
    # classify this sample, so the reader can still see what would have been
    # measured over it (2 slices, 1 completed operation).
    assert metrics["orphan_count"]["count_basis"] == "paired_net_slices"
    assert metrics["orphan_count"]["sample_size"] == 2
    assert metrics["orphan_count"]["status"] == "unavailable"


def test_ambiguous_pairing_degrades_paired_derivations_without_faking_a_sample(
    tmp_path: Path,
) -> None:
    raw = raw_report((deal(2, "in"), deal(3, "out", 2.0)))
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, raw, snapshot=_write(run, raw))
    projection = snapshot_projection(conn, result.backtest_id)
    metrics = _metrics(projection)
    assert metrics["net_profit"]["status"] == "available"
    assert metrics["ambiguous_deal_count"]["value"] == 1
    assert metrics["ambiguous_deal_count"]["status"] == "available"
    # Everything derived from the pairer's attribution is inconclusive WITH ITS
    # REASON, never a plausible-looking statistic over a refused attribution.
    for identifier in ("paired_sample_count", "payoff_ratio", "recorded_cost_total",
                       "orphan_count"):
        assert metrics[identifier]["status"] == "inconclusive", identifier
        assert metrics[identifier]["reason"] == "ambiguous_pairing_attribution", identifier
        assert metrics[identifier]["value"] is None, identifier
    quality = next(p for p in projection["panels"] if p["key"] == "sample_quality")
    flags = {flag["identifier"]: flag for flag in quality["flags"]}
    assert flags["pairing_ok"]["value"] is False
    for panel in (p for p in projection["panels"] if p["key"] in {
        "by_year", "by_weekday", "by_duration", "by_side", "monthly",
        "net_result_distribution", "paired_net_significance",
    }):
        assert panel["status"] == "inconclusive", panel["key"]
        assert panel["rows"] == [], panel["key"]
    costs = next(p for p in projection["panels"] if p["key"] == "declared_cost_scenario")
    assert costs["status"] == "not_applicable"
    assert costs["reason"] == "no_cost_model_was_declared_for_this_run"


def test_display_groups_cover_every_registered_metric_exactly_once() -> None:
    validate_display_groups()
    shown = [
        (registry, identifier)
        for _, _, entries in display_groups() for registry, identifier in entries
    ]
    assert len(shown) == len(set(shown))
    assert {identifier for registry, identifier in shown if registry == "rich"} == set(
        RICH_METRIC_DEFINITIONS
    )
    assert {identifier for registry, identifier in shown if registry == "native"} == set(
        METRIC_DEFINITIONS
    )


# --------------------------------------------------------------------------- #
# Ambiguous attribution must degrade EVERY paired population
# --------------------------------------------------------------------------- #

# Two fully attributed slices (one win, one loss) plus an un-matched closing deal:
# the pairer refuses that last deal, so `pairing_ok` is false while genuine slice
# statistics exist and could be published as if they were complete.
MIXED_AMBIGUOUS_DEALS = (
    deal(2, "in"),
    deal(3, "out"),
    deal(4, "in"),
    deal(5, "out", profit=-5.0),
    deal(6, "out", 2.0),
)


def test_ambiguous_pairing_degrades_every_paired_population(tmp_path: Path) -> None:
    """ONE refused deal must degrade every population the pairer produced.

    The degraded set is DERIVED from the versioned registry through
    `depends_on_paired_attribution`, not listed here, so a newly registered
    population measured over the pairer's attribution cannot silently keep
    publishing a plausible-looking average -- which is exactly how the
    winning/losing subsets escaped: their populations are
    `winning_paired_net_slices`/`losing_paired_net_slices`, and a classifier that
    looked only for the whole-sample basis left both averages AVAILABLE.

    The closing-deal (gross) and native populations come from the report's own deal
    rows, so they stay measured and are NOT suppressed by pairing uncertainty.
    """
    raw = raw_report(MIXED_AMBIGUOUS_DEALS)
    path = tmp_path / "ambiguous.db"
    conn = db.connect(path)
    run = _run(conn)
    result = _ingest(run, raw, snapshot=_write(run, raw))
    conn.close()

    reopened = db.connect(path)
    try:
        retained = snapshot_identity_rows(reopened, result.backtest_id)
        assert len(retained) == 1 and retained[0].raw_report == raw
        projection = snapshot_projection(reopened, result.backtest_id)
        assert projection["available"] is True
        metrics = _metrics(projection)
        quality = next(p for p in projection["panels"] if p["key"] == "sample_quality")
        flags = {flag["identifier"]: flag for flag in quality["flags"]}

        # The premise, asserted rather than assumed: real win AND loss slices were
        # attributed, and one deal was refused.
        assert flags["pairing_ok"]["value"] is False
        assert metrics["ambiguous_deal_count"]["value"] >= 1
        assert metrics["paired_sample_count"]["value"] is None

        paired_family = {
            identifier for identifier in RICH_METRIC_DEFINITIONS
            if depends_on_paired_attribution(identifier)
        }
        assert {
            "average_net_win", "average_net_loss", "paired_sample_count",
            "net_win_rate_percent", "payoff_ratio", "recorded_cost_total",
            "orphan_count", "real_exposure_percent",
        } <= paired_family
        for identifier in paired_family:
            metric = metrics[identifier]
            assert metric["status"] == "inconclusive", identifier
            assert metric["value"] is None, identifier
            assert metric["reason"] == "ambiguous_pairing_attribution", identifier

        # Not suppressed: report-derived and native evidence keeps its measurement,
        # and its population sizes are REAL counts rather than `not_applicable`.
        for identifier in (
            "net_profit", "gross_profit", "win_rate_percent", "average_win",
            "average_loss", "trade_count", "native_total_deals", "ambiguous_deal_count",
        ):
            assert metrics[identifier]["status"] == "available", identifier
        assert metrics["trade_count"]["sample_basis"] == "closing_deal_rows"
        assert metrics["trade_count"]["sample_size"] == 3
        assert metrics["average_win"]["sample_basis"] == "winning_closing_deal_rows"
        assert metrics["average_win"]["sample_size"] == 2
        assert metrics["average_loss"]["sample_basis"] == "losing_closing_deal_rows"
        assert metrics["average_loss"]["sample_size"] == 1
        assert metrics["ambiguous_deal_count"]["sample_basis"] == "reported_deal_rows"
        assert metrics["ambiguous_deal_count"]["sample_size"] == 5
    finally:
        reopened.close()


# --------------------------------------------------------------------------- #
# The orphan pass's OWN refusal must reach every metric it measures
# --------------------------------------------------------------------------- #

# ONE valid opening/closing pair: a complete, unambiguously attributed operation
# (`pairing_ok`), and a sample the robust hold-threshold fallback REFUSES to
# classify (`too_few_trades`, fewer than its own minimum). The refusal is the
# classifier's real outcome, produced here rather than faked by patching the
# result: the point of this test is that the reused reading must carry that
# refusal instead of the zeros the `IntegrityReport` fills in when no threshold
# could be resolved.
ONE_COMPLETED_TRADE = (deal(2, "in"), deal(3, "out"))


# The identifiers whose meaning depends on the orphan classification, named here
# as the classifier's own policy reads them: the orphan pass's three findings, the
# two threshold figures, and the two results that are DEFINED relative to the
# orphan spans (the net outside them, and the time in market that excludes them).
ORPHAN_DEPENDENT_IDENTIFIERS = (
    "orphan_count", "orphan_days", "orphan_threshold_days",
    "orphan_threshold_median_days", "net_attributed_to_orphans",
    "net_excluding_orphans", "real_exposure_percent",
)


def test_display_group_labels_name_the_counting_unit() -> None:
    """Each group label names its unit, and none claims a different one.

    The three populations in this area are genuinely different denominators -- a
    completed OPERATION (a provable opening through full closure, counted once), a
    closing DEAL row (the gross column the summary publishes) and a paired SLICE (a
    prorated net, where a partial exit adds another slice to the SAME operation).
    `Estadística por operación cerrada` named the provable completed lifecycle for a
    group measured over MT5 closing-deal rows, which is a different series; the
    labels now say which unit each group is over.
    """
    labels = {key: label for key, label, _ in display_groups()}
    assert labels["closing"] == "Estadística por deal de cierre (bruto)"
    assert "deal de cierre" in labels["closing"].casefold()
    assert "operación cerrada" not in labels["closing"].casefold()
    assert labels["paired"] == (
        "Estadística por tramo emparejado (neto, incluye cierres parciales)"
    )
    assert "tramo" in labels["paired"].casefold()
    assert "cierres parciales" in labels["paired"].casefold()
    assert labels["trades"] == "Operaciones, deals y tramos"
    assert labels["integrity"] == "Atribución, exposición y tramos marcados"


def test_two_marked_orphans_from_one_target_lifecycle_survive_reopen(
    tmp_path: Path,
) -> None:
    """The POSITIVE B2 counterexample, through persistence and close/reopen.

    ONE target operation is partially closed twice (20 and 40 days later) while nine
    ordinary one-hour controls keep the sample above the robust fallback's own
    minimum, so the UNCHANGED classifier marks BOTH target slices as orphans -- two
    findings from ONE completed operation.

    The three quantities the payload must keep apart: the CLASSIFICATION SAMPLE (11
    paired slices, the findings' population), the CLASSIFIED SUBSET (2 marked
    findings), and the per-slice duration SUM (20 + 40 = 60 days) against the
    lifecycle's calendar span (40 days, the two slices are nested). Costs are charged
    once per leg with the entry's own prorated across the pair, currency travels with
    amounts only, and the availability reasons are the derivation's own.
    """
    from rtb.reporting.trades import pair_report_deals

    raw = raw_report(two_orphan_target())
    report = parse_report_bytes(raw)
    pricing = pair_report_deals(report)
    target = [trade for trade in pricing.trades if trade.entry_deal_ticket == 2]
    # The premise, asserted rather than assumed: ONE opening closed by TWO slices.
    assert pricing.pairing_ok is True
    assert len(target) == 2
    assert sum(trade.volume for trade in target) == pytest.approx(1.0)
    assert {trade.exit_deal_ticket for trade in target} == {3, 4}
    assert len(pricing.trades) == 11

    path = tmp_path / "orphan-positive.db"
    conn = db.connect(path)
    run = _run(conn, suffix="orphan-positive")
    result = _ingest(run, raw, snapshot=_write(run, raw))
    conn.close()

    reopened = db.connect(path)
    try:
        projection = snapshot_projection(reopened, result.backtest_id)
    finally:
        reopened.close()
    assert projection["available"] is True
    metrics = _metrics(projection)
    labels = {group["key"]: group["label"] for group in projection["groups"]}

    # (1) ONE lifecycle counted once, TWO classified slices, and the classification
    #     sample reported separately from the classified subset.
    assert metrics["completed_trade_count"]["value"] == 10
    assert metrics["incomplete_trade_count"]["value"] == 0
    assert metrics["paired_slice_count"]["value"] == 11
    assert metrics["native_total_deals"]["value"] == 21
    assert metrics["native_total_trades"]["value"] == 11
    assert metrics["orphan_count"]["value"] == 2
    assert metrics["paired_sample_count"]["value"] == 11
    assert metrics["orphan_count"]["value"] < metrics["paired_sample_count"]["value"]

    # (2) Population, unit and status on every finding, with the reason named.
    for identifier in ("orphan_count", "orphan_days", "net_attributed_to_orphans"):
        metric = metrics[identifier]
        assert metric["status"] == "available", identifier
        assert metric["count_basis"] == "paired_net_slices", identifier
        assert metric["sample_basis"] == "paired_net_slices", identifier
        assert metric["sample_size"] == 11, identifier
        assert metric["reason"] == "reused_rtb_derivation", identifier
    assert metrics["orphan_count"]["unit"] == "count"
    assert metrics["orphan_days"]["unit"] == "days"
    assert metrics["net_attributed_to_orphans"]["unit"] == "account_currency"

    # (3) Duration is the SUM of the marked slices' own holds, not their calendar
    #     union, and the registered meaning says exactly that.
    assert metrics["orphan_days"]["value"] == pytest.approx(60.0)
    assert "summed per slice" in metrics["orphan_days"]["meaning"]
    assert "calendar union" in metrics["orphan_days"]["meaning"]

    # (4) Net and costs: once per leg, entry costs prorated across the pair, and the
    #     marked slices explain the whole target lifecycle.
    legs = [item for item in report.deals if item.type.strip().casefold() != "balance"]
    assert len(legs) == 21
    target_legs = [item for item in legs if item.deal in (2, 3, 4)]
    assert metrics["net_attributed_to_orphans"]["value"] == pytest.approx(
        sum(item.profit + item.commission + item.swap for item in target_legs)
    )
    assert metrics["net_attributed_to_orphans"]["value"] == pytest.approx(15.5)
    assert metrics["net_excluding_orphans"]["value"] == pytest.approx(63.0)
    assert metrics["net_attributed_to_orphans"]["currency"] == "USD"
    assert metrics["net_excluding_orphans"]["currency"] == "USD"
    assert metrics["orphan_days"]["currency"] is None
    assert metrics["orphan_count"]["currency"] is None
    assert metrics["recorded_cost_total"]["value"] == pytest.approx(
        sum(item.commission + item.swap for item in legs)
    )
    assert metrics["recorded_cost_total"]["value"] == pytest.approx(-31.5)
    assert metrics["recorded_commission_total"]["value"] == pytest.approx(-21.0)
    assert metrics["recorded_swap_total"]["value"] == pytest.approx(-10.5)

    # (5) Exposure keeps the two bases visible: the marked slices leave real below
    #     nominal, which is the only direction the pair can move.
    assert metrics["real_exposure_percent"]["value"] < (
        metrics["nominal_exposure_percent"]["value"]
    )
    assert metrics["real_exposure_percent"]["sample_basis"] == "paired_net_slices"

    # (6) The group labels name the units this payload is measured over.
    assert labels["closing"] == "Estadística por deal de cierre (bruto)"
    assert "tramo" in labels["paired"].casefold()
    assert "tramos marcados" in labels["integrity"].casefold()


def test_unavailable_orphan_analysis_is_not_measured_zero(tmp_path: Path) -> None:
    """An orphan pass that never classified must not publish zeros as results.

    `rtb.reporting.integrity` resolves its hold threshold in one of two ways and
    REFUSES to classify below its own minimum sample, reporting
    `orphan_unavailable_kind` rather than "no orphans found". Its `orphan_days`,
    `net_attributed_to_orphans`, `net_excluding_orphans` and the exposure
    fractions are nevertheless computed from the empty orphan tuple -- because
    the dataclass has no way to carry "not classified" in a number -- so every
    consumer that copies them publishes a plausible-looking measurement for an
    analysis that never ran.

    The claim is about THE REUSED READING, and it is checked after a real
    persist/close/reopen round trip so the refusal is proved to survive the
    durable extension rather than only the in-process value.
    """
    path = tmp_path / "orphan.db"
    raw = raw_report(ONE_COMPLETED_TRADE)
    conn = db.connect(path)
    run = _run(conn, suffix="orphan")
    result = _ingest(run, raw, snapshot=_write(run, raw))
    conn.close()

    reopened = db.connect(path)
    try:
        projection = snapshot_projection(reopened, result.backtest_id)
        assert projection["available"] is True
        metrics = _metrics(projection)
        flags = {
            flag["identifier"]: flag
            for panel in projection["panels"] if panel["key"] == "sample_quality"
            for flag in panel["flags"]
        }
        # The premise, asserted rather than assumed: the pairer attributed every
        # deal, so this is NOT the already-handled ambiguous-attribution case.
        assert flags["pairing_ok"]["value"] is True
        assert metrics["paired_sample_count"]["value"] == 1
        assert metrics["completed_trade_count"]["value"] == 1

        for identifier in ORPHAN_DEPENDENT_IDENTIFIERS:
            metric = metrics[identifier]
            assert metric["value"] is None, (identifier, metric)
            assert metric["status"] == "unavailable", (identifier, metric)
            assert metric["reason"].endswith("too_few_trades"), (identifier, metric)

        # The tuple above is not a second hand-kept list: it must be exactly what
        # the registry's own dependency semantics derive, or the copy site could
        # drift from the contract again.
        from rtb.backtest_snapshot_analysis import depends_on_orphan_classification
        from rtb.backtest_snapshot_contract import validate_orphan_classification

        validate_orphan_classification()
        derived = {
            identifier for identifier in RICH_METRIC_DEFINITIONS
            if depends_on_orphan_classification(identifier)
        }
        assert derived == set(ORPHAN_DEPENDENT_IDENTIFIERS)

        # NOTHING NESTED IN THE PRESENTED PAYLOAD may carry an orphan-derived value
        # marked as measured: the groups, the panels and any future section are
        # copies of the same reading, so a filler zero must not survive in one of
        # them while the metric itself is honestly unavailable.
        def walk(node: object) -> None:
            if isinstance(node, dict):
                name = node.get("identifier") or node.get("field")
                if name in derived:
                    assert node.get("status") != "available", node
                    assert node.get("value") is None, node
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        walk(projection)

        # The independent evidence keeps its measurement: the nominal exposure is
        # position-time over the measured window and never consults the orphan
        # pass, and the lifecycle counts are the pairer's own true zeros.
        assert metrics["nominal_exposure_percent"]["status"] == "available"
        assert metrics["measured_window_days"]["status"] == "available"
        assert metrics["ambiguous_deal_count"]["status"] == "available"
        for identifier in (
            "completed_trade_count", "incomplete_trade_count", "paired_slice_count",
            "native_total_deals", "net_profit",
        ):
            assert metrics[identifier]["status"] == "available", identifier
    finally:
        reopened.close()


def _paired_slices(holds: Sequence[float], *, profit: float = 10.0) -> tuple:
    """One opening/closing pair per hold, in chronological order, fully attributed.

    Each pair opens a day after the previous one and closes `hold` hours later, so
    the sample is ordered and the ONLY thing that varies between the cases below is
    the hold distribution the orphan classifier reasons about.
    """
    deals = []
    ticket = 2
    for index, hold in enumerate(holds):
        opened = datetime(2024, 1, 2) + timedelta(days=index)
        deals.append(deal(ticket, "in", time=opened))
        ticket += 1
        deals.append(deal(ticket, "out", time=opened + timedelta(hours=hold),
                          profit=profit))
        ticket += 1
    return tuple(deals)


def test_a_scoped_read_never_serves_another_candidates_row_on_the_shared_run(
    tmp_path: Path,
) -> None:
    """The DECLARED candidate and run are part of the scope, so a shared run cannot leak.

    The run identity covers the binding, the metrics and the ordered deals -- not the
    candidate -- so one canonical run may be bound to two candidates. Whose extension
    the reader gets is therefore decided by the candidate and run it DECLARES, never
    by which row exists.
    """
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, TWO_DEALS, snapshot=_write(run, TWO_DEALS))
    row = snapshot_identity_rows(conn, result.backtest_id)[0]

    owned = snapshot_projection(
        conn, result.backtest_id,
        association=SnapshotAssociation(
            role=RunRole.INITIAL_IS, stage="in-sample", candidate_id=run.candidate_id,
            run_identity=row.run_identity,
        ),
    )
    assert owned["available"] is True
    assert owned["identity"]["candidate_id"] == run.candidate_id
    assert owned["identity"]["run_identity"] == row.run_identity

    for foreign_candidate in ("20260804-eurusd-h1-other-001", run.candidate_id + "-x"):
        foreign = snapshot_projection(
            conn, result.backtest_id,
            association=SnapshotAssociation(
                role=RunRole.INITIAL_IS, stage="in-sample",
                candidate_id=foreign_candidate, run_identity=row.run_identity,
            ),
        )
        assert foreign["available"] is False, foreign_candidate
        assert foreign["unavailable_reason"] == (
            "no_retained_extension_for_the_declared_association"
        )
        assert foreign["identity"] is None and foreign["groups"] == []
        assert run.candidate_id not in str(foreign)

    # A run identity the retained row does not carry is equally not matched.
    wrong_run = snapshot_projection(
        conn, result.backtest_id,
        association=SnapshotAssociation(
            role=RunRole.INITIAL_IS, stage="in-sample", candidate_id=run.candidate_id,
            run_identity="0" * 64,
        ),
    )
    assert wrong_run["available"] is False
    assert wrong_run["identity"] is None and wrong_run["groups"] == []


def test_a_candidate_without_its_own_extension_is_absent_on_a_shared_run(
    tmp_path: Path,
) -> None:
    """A shared run is not a substitute: no own extension means an honest absence.

    The owner's row exists on the run and the other candidate is bound to the SAME
    run without retaining anything of its own, so its declared scope must report
    absence rather than handing it the owner's evidence: the RUN is shared, the
    evidence is not.
    """
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, TWO_DEALS, snapshot=_write(run, TWO_DEALS))
    owned = snapshot_identity_rows(conn, result.backtest_id)[0]
    campaign_db_id = int(conn.execute(
        "SELECT campaign_id FROM candidates WHERE id=?", (run.candidate_db_id,)
    ).fetchone()[0])
    other = _candidate(conn, campaign_db_id, "shared-silent",
                       lineage_strategy_id=run.binding.strategy_id)
    rows = snapshot_identity_rows(conn, result.backtest_id)
    assert len(rows) == 1 and rows[0].candidate_id == run.candidate_id

    absent = snapshot_projection(
        conn, result.backtest_id,
        association=SnapshotAssociation(
            role=RunRole.INITIAL_IS, stage="in-sample", candidate_id=other.candidate_id,
            run_identity=owned.run_identity,
        ),
    )
    assert absent["available"] is False
    assert absent["unavailable_reason"] == (
        "no_retained_extension_for_the_declared_association"
    )
    assert absent["identity"] is None and absent["groups"] == []
    assert run.candidate_id not in str(absent)
    # The OWNER is unaffected: the same run still answers its own candidate.
    owned_read = snapshot_projection(
        conn, result.backtest_id,
        association=SnapshotAssociation(
            role=RunRole.INITIAL_IS, stage="in-sample", candidate_id=run.candidate_id,
            run_identity=owned.run_identity,
        ),
    )
    assert owned_read["available"] is True
    assert owned_read["identity"]["candidate_id"] == run.candidate_id


def test_two_candidates_each_own_their_initial_extension_on_one_shared_run(
    tmp_path: Path,
) -> None:
    """Migration 092's whole point: a shared canonical run carries BOTH extensions.

    `rtb.storage.ingest.run_hash()` covers the binding, the metrics and the ordered
    deals and NOT the candidate, so one canonical run may legitimately be bound to two
    candidates. Before 092 the second candidate's own extension collided with the
    first one's identity and the writer refused it as a conflicting payload, which
    propagated out of the deduped ingest transaction. The identity is now
    candidate-scoped, so both retain their own evidence on the SAME run: each scoped
    read answers its own candidate, each replay is an idempotent no-op that keeps its
    own first commit time, and a conflicting payload for one candidate never disturbs
    the other's row.
    """
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, TWO_DEALS, snapshot=_write(run, TWO_DEALS))
    owned = snapshot_identity_rows(conn, result.backtest_id)[0]
    campaign_db_id = int(conn.execute(
        "SELECT campaign_id FROM candidates WHERE id=?", (run.candidate_db_id,)
    ).fetchone()[0])
    other = _candidate(conn, campaign_db_id, "shared-other",
                       lineage_strategy_id=run.binding.strategy_id)
    other_raw = raw_report((deal(2, "in"), deal(3, "out"), deal(4, "in"), deal(5, "out")))
    LATER = "2026-10-01T00:00:00Z"

    second, is_new = record_snapshot(
        conn, backtest_id=result.backtest_id, candidate_db_id=other.id,
        recorded_at_utc=LATER,
        write=_write(run, other_raw, run_identity=owned.run_identity,
                     role=RunRole.INITIAL_IS, candidate_id=other.candidate_id),
        expected_stage="in-sample",
    )
    assert is_new is True
    rows = snapshot_identity_rows(conn, result.backtest_id)
    assert len(rows) == 2
    assert {row.candidate_id for row in rows} == {run.candidate_id, other.candidate_id}
    # ONE run, ONE run identity: the candidates differ, the run does not.
    assert {row.run_identity for row in rows} == {owned.run_identity}
    assert {row.report_sha256 for row in rows} == {owned.report_sha256, second.report_sha256}

    # Each candidate reads ONLY its own row under its own declared scope.
    for candidate, row in ((run.candidate_id, owned), (other.candidate_id, second)):
        scoped = snapshot_projection(
            conn, result.backtest_id,
            association=SnapshotAssociation(
                role=RunRole.INITIAL_IS, stage="in-sample", candidate_id=candidate,
                run_identity=owned.run_identity,
            ),
        )
        assert scoped["available"] is True, candidate
        assert scoped["identity"]["candidate_id"] == candidate
        assert scoped["evidence"]["report_sha256"] == row.report_sha256, candidate
        assert scoped["evidence"]["persisted_generations"] == 1, candidate

    # An EXACT replay of each candidate's own evidence is a no-op that preserves the
    # FIRST commit time, even with a later `recorded_at_utc` on the replay call.
    for candidate, raw, db_id, first_recorded in (
        (run.candidate_id, TWO_DEALS, run.candidate_db_id, RECORDED),
        (other.candidate_id, other_raw, other.id, LATER),
    ):
        again, created = record_snapshot(
            conn, backtest_id=result.backtest_id, candidate_db_id=db_id,
            recorded_at_utc="2027-01-01T00:00:00Z",
            write=_write(run, raw, run_identity=owned.run_identity,
                         role=RunRole.INITIAL_IS, candidate_id=candidate),
            expected_stage="in-sample",
        )
        assert created is False, candidate
        assert again.recorded_at_utc == first_recorded, candidate
    assert len(snapshot_identity_rows(conn, result.backtest_id)) == 2

    # A CONFLICTING payload for the FIRST candidate is still refused, and the second
    # candidate's retained row is untouched by the refusal.
    with pytest.raises(SnapshotConflictError):
        record_snapshot(
            conn, backtest_id=result.backtest_id, candidate_db_id=run.candidate_db_id,
            recorded_at_utc=RECORDED,
            write=_write(run, other_raw, run_identity=owned.run_identity,
                         role=RunRole.INITIAL_IS, candidate_id=run.candidate_id),
            expected_stage="in-sample",
        )
    rows = snapshot_identity_rows(conn, result.backtest_id)
    assert len(rows) == 2
    assert {row.report_sha256 for row in rows} == {owned.report_sha256, second.report_sha256}
    assert {row.id for row in rows} == {owned.id, second.id}


# --------------------------------------------------------------------------- #
# The payload may not speak for itself: a RE-HASHED identity lie is still refused
# --------------------------------------------------------------------------- #

_PAYLOAD_ROW_MISMATCH = "retained_snapshot_payload_disagrees_with_its_persisted_row"
_MALFORMED = "persisted_snapshot_payload_is_malformed"

# Each case tampers ONE field of a retained payload's identity, keyed BY that field so
# a case cannot silently go missing. `role`, `stage` and `attempt_identity` remain
# valid contract values, so the tampered payload is RE-HASHED and every check the read
# path already performs (raw digest, rich binding) still passes -- only the
# persisted-identity comparison can refuse them. The version fields are pinned by the
# contract's own literals, so tampering those makes the payload unreadable on purpose:
# both outcomes are honest refusals, never a fallback to another row.
_IDENTITY_TAMPER_CASES: dict[str, tuple[str, object, str, str]] = {
    "foreign_role": ("role", "selected_is", "rehashed", _PAYLOAD_ROW_MISMATCH),
    "foreign_stage": ("stage", "out-of-sample", "rehashed", _PAYLOAD_ROW_MISMATCH),
    "foreign_attempt": (
        "attempt_identity", "attempt-foreign", "rehashed", _PAYLOAD_ROW_MISMATCH,
    ),
    "foreign_schema_version": ("schema_version", 2, "unparsable", _MALFORMED),
    "foreign_calculation_version": (
        "calculation_version", "backtest-snapshot-v2", "unparsable", _MALFORMED,
    ),
    "foreign_rich_calculation_version": (
        "rich_calculation_version", "backtest-rich-v2", "unparsable", _MALFORMED,
    ),
}


def _tamper_retained_identity(
    conn: sqlite3.Connection, row_id: int, field: str, value: object,
) -> str:
    """Rewrite ONE identity field of a retained payload and RE-HASH its bindings.

    Test-owned corruption of a disposable database: the production trigger refuses
    every UPDATE, which is why it is dropped for these statements. Returns
    `"rehashed"` when the tampered payload still validates against the contract -- so
    the raw-digest and rich-binding checks PASS and only the persisted-identity
    comparison can refuse it -- or `"unparsable"` when the contract itself refuses it.
    """
    snapshot_doc = json.loads(conn.execute(
        "SELECT snapshot_json FROM backtest_snapshots WHERE id=?", (row_id,)
    ).fetchone()[0])
    rich_doc = json.loads(conn.execute(
        "SELECT rich_json FROM backtest_snapshots WHERE id=?", (row_id,)
    ).fetchone()[0])
    if field == "rich_calculation_version":
        rich_doc["calculation_version"] = value
    else:
        snapshot_doc["identity"][field] = value
    conn.execute("DROP TRIGGER backtest_snapshots_no_update")
    try:
        snapshot = BacktestSnapshot.model_validate_json(json.dumps(snapshot_doc))
        rich_doc["snapshot_content_sha256"] = snapshot_content_sha256(snapshot)
        rich = RichAnalysis.model_validate_json(json.dumps(rich_doc))
    except ValueError:
        conn.execute(
            "UPDATE backtest_snapshots SET snapshot_json=?, rich_json=? WHERE id=?",
            (json.dumps(snapshot_doc), json.dumps(rich_doc), row_id),
        )
        return "unparsable"
    conn.execute(
        "UPDATE backtest_snapshots SET snapshot_json=?, rich_json=?, "
        "snapshot_content_sha256=?, rich_content_sha256=? WHERE id=?",
        (json.dumps(snapshot_doc), json.dumps(rich_doc),
         snapshot_content_sha256(snapshot), rich_content_sha256(rich), row_id),
    )
    return "rehashed"


@pytest.mark.parametrize("identifier", sorted(_IDENTITY_TAMPER_CASES))
def test_a_payload_that_lies_about_its_identity_is_never_served(
    tmp_path: Path, identifier: str,
) -> None:
    """The ROW is the authority even when the payload has been re-hashed.

    A scoped read matches the ROW's identity against the caller's declared facts, so a
    payload that agrees about the candidate and the run while claiming a foreign role,
    stage or attempt must still be refused -- otherwise corrupt bytes would serve
    another association's identity, context and values.
    """
    field, value, expected_branch, expected_reason = _IDENTITY_TAMPER_CASES[identifier]
    conn = _open(tmp_path)
    run = _run(conn)
    result = _ingest(run, TWO_DEALS, snapshot=_write(run, TWO_DEALS))
    row = snapshot_identity_rows(conn, result.backtest_id)[0]
    assert _tamper_retained_identity(conn, row.id, field, value) == expected_branch

    projection = snapshot_projection(
        conn, result.backtest_id,
        association=SnapshotAssociation(
            role=RunRole.INITIAL_IS, stage="in-sample", candidate_id=run.candidate_id,
            run_identity=row.run_identity,
        ),
    )
    assert projection["available"] is False, identifier
    assert projection["unavailable_reason"] == expected_reason, identifier
    # No foreign identity, context, group, panel or value reaches the caller.
    assert projection["identity"] is None, identifier
    assert projection["context"] is None, identifier
    assert projection["groups"] == [] and projection["panels"] == [], identifier
    assert projection["summary"]["values"] == [], identifier
    leaked = json.dumps(projection)
    assert run.candidate_id not in leaked, identifier
    if expected_branch == "rehashed":
        assert str(value) not in leaked, identifier


def test_the_robust_orphan_pass_measures_a_real_orphan_and_a_real_zero(
    tmp_path: Path,
) -> None:
    """A classified pass publishes numbers, including a genuine zero, unchanged.

    Twelve one-hour operations and one held ten hours: the robust threshold is five
    times the sample's own median hold, so the long one IS an orphan and the rest
    are not. Both the finding and the exposure split are then measurements -- the
    case the refusal must never be confused with.
    """
    raw = raw_report(_paired_slices([1.0] * 12 + [10.0]))
    conn = _open(tmp_path)
    run = _run(conn, suffix="orphan-robust")
    result = _ingest(run, raw, snapshot=_write(run, raw))
    metrics = _metrics(snapshot_projection(conn, result.backtest_id))
    assert metrics["orphan_count"]["status"] == "available"
    assert metrics["orphan_count"]["value"] == 1
    assert metrics["orphan_days"]["value"] == pytest.approx(10.0 / 24.0)
    assert metrics["net_attributed_to_orphans"]["status"] == "available"
    assert metrics["real_exposure_percent"]["status"] == "available"
    assert metrics["real_exposure_percent"]["value"] < (
        metrics["nominal_exposure_percent"]["value"]
    )
    # Thirteen slice holds is the population the findings were measured over.
    for identifier in ("orphan_count", "orphan_days", "net_attributed_to_orphans",
                       "net_excluding_orphans"):
        assert metrics[identifier]["count_basis"] == "paired_net_slices", identifier
        assert metrics[identifier]["sample_basis"] == "paired_net_slices", identifier
        assert metrics[identifier]["sample_size"] == 13, identifier


def test_a_declared_orphan_bound_measures_without_the_robust_minimum(
    tmp_path: Path,
) -> None:
    """The caller's OWN declared bound classifies a sample the fallback refuses.

    One operation is below the robust fallback's minimum, so its default reading is
    the refusal asserted in the test above; supplying the existing declared policy
    -- never a threshold invented here -- makes the same zero a measurement.
    """
    from rtb.reporting.integrity import OrphanPolicy

    raw = raw_report(ONE_COMPLETED_TRADE)
    conn = _open(tmp_path)
    run = _run(conn, suffix="orphan-declared")
    result = _ingest(
        run, raw,
        snapshot=_write(run, raw, orphan_policy=OrphanPolicy.declared(10.0)),
    )
    metrics = _metrics(snapshot_projection(conn, result.backtest_id))
    assert metrics["orphan_count"]["status"] == "available"
    assert metrics["orphan_count"]["value"] == 0
    assert metrics["orphan_days"]["value"] == 0.0
    assert metrics["net_attributed_to_orphans"]["value"] == 0.0
    # The declared bound classifies ONE paired slice, not "one position".
    assert metrics["orphan_count"]["count_basis"] == "paired_net_slices"
    assert metrics["orphan_count"]["sample_size"] == 1
    # The two bases are genuinely different and neither is rebased onto the other:
    # the synthetic report's own summary label states 0.00 net while its two deal
    # rows carry +10.00 profit and -3.00 of recorded costs, so the paired net total
    # (7.00) and the summary's `net_profit` must NOT be asserted equal.
    assert metrics["net_excluding_orphans"]["value"] == pytest.approx(7.0)
    assert metrics["net_profit"]["value"] == pytest.approx(0.0)
    assert metrics["nominal_exposure_percent"]["status"] == "available"


def test_a_degenerate_median_refuses_the_orphan_pass_with_its_own_reason(
    tmp_path: Path,
) -> None:
    """A ZERO median hold is a second refusal, and it is reported as itself.

    Ten operations that open and close at the same instant: the fallback's median is
    zero, so no threshold can be derived. The precise cause travels to every
    dependent metric -- a reader can tell this apart from a sample that was too
    small -- and no zero is published as a finding.
    """
    raw = raw_report(_paired_slices([0.0] * 10))
    conn = _open(tmp_path)
    run = _run(conn, suffix="orphan-degenerate")
    result = _ingest(run, raw, snapshot=_write(run, raw))
    metrics = _metrics(snapshot_projection(conn, result.backtest_id))
    assert metrics["paired_sample_count"]["value"] == 10
    for identifier in ORPHAN_DEPENDENT_IDENTIFIERS:
        metric = metrics[identifier]
        assert metric["value"] is None, (identifier, metric)
        assert metric["status"] == "unavailable", (identifier, metric)
        assert metric["reason"] == "orphan_classification_unavailable:degenerate_median", (
            identifier, metric,
        )
        # A population the refusal cannot report is `not_applicable` (the resolved
        # POLICY figures), and every population it CAN report keeps its denominator:
        # ten slices, none of them measured. Which one applies is read off the
        # registry rather than listed here.
        if metric["count_basis"] == "not_applicable":
            assert metric["sample_basis"] == "not_applicable", identifier
            assert metric["sample_size"] is None, identifier
            continue
        assert metric["sample_basis"] == "paired_net_slices", identifier
        assert metric["sample_size"] == 10, identifier
    assert metrics["nominal_exposure_percent"]["status"] == "available"


# --------------------------------------------------------------------------- #
# The B2 target: ONE lifecycle, TWO classified slices, ONE declared population
# --------------------------------------------------------------------------- #


def test_one_target_lifecycle_is_two_classified_slices_on_their_own_population(
    tmp_path: Path,
) -> None:
    """The B2 proof, through persistence and close/reopen.

    ONE TARGET operation is opened once and fully closed by TWO partial exits, so
    the run holds 1 completed operation, 2 classified closing slices and 3 deal rows.
    Nine ordinary control operations take the paired sample to 11 -- above the
    classifier's unchanged minimum of 10 -- so the orphan pass really runs and its
    zero is a MEASUREMENT rather than the refusal the same fixture produces below it.

    The corrected claim is the POPULATION: the orphan findings (and the paired
    statistics) are measured over the 11 SLICES, while the completed-operation
    headline counts 10 operations (1 target + 9 controls). The difference is exactly
    the target's second slice, and nothing is rebased onto anything else.
    """
    from rtb.reporting.trades import pair_report_deals

    raw = raw_report(TWO_SLICE_TARGET + control_operations(9))
    report = parse_report_bytes(raw)
    pricing = pair_report_deals(report)
    # The premise, asserted rather than assumed: the target really is TWO slices of
    # ONE opening volume, and the pairing attributed every deal.
    target = [trade for trade in pricing.trades if trade.entry_deal_ticket == 2]
    assert pricing.pairing_ok is True
    assert len(target) == 2
    assert sum(trade.volume for trade in target) == pytest.approx(1.0)
    assert {trade.exit_deal_ticket for trade in target} == {3, 4}
    assert len(pricing.trades) == 11

    path = tmp_path / "paired-slices.db"
    conn = db.connect(path)
    run = _run(conn, suffix="orphan-slices")
    result = _ingest(run, raw, snapshot=_write(run, raw))
    conn.close()

    reopened = db.connect(path)
    try:
        projection = snapshot_projection(reopened, result.backtest_id)
    finally:
        reopened.close()
    assert projection["available"] is True
    metrics = _metrics(projection)

    # (1) Total counts stay transparent. 10 operations, 11 slices, 21 deal rows, and
    #     the single extra slice IS the target's second exit.
    assert metrics["completed_trade_count"]["value"] == 10
    assert metrics["incomplete_trade_count"]["value"] == 0
    assert metrics["paired_slice_count"]["value"] == 11
    assert metrics["native_total_deals"]["value"] == 21
    assert metrics["native_total_trades"]["value"] == 11
    assert (
        metrics["paired_slice_count"]["value"]
        - metrics["completed_trade_count"]["value"]
    ) == 1

    # (2) The orphan pass ran, and the population it reports is the SLICES.
    assert metrics["orphan_count"]["status"] == "available"
    assert metrics["orphan_count"]["value"] == 0
    assert metrics["orphan_days"]["status"] == "available"
    assert metrics["orphan_days"]["value"] == 0.0
    assert metrics["net_attributed_to_orphans"]["status"] == "available"
    assert metrics["net_attributed_to_orphans"]["value"] == 0.0
    for identifier in ("orphan_count", "orphan_days", "net_attributed_to_orphans",
                       "net_excluding_orphans", "real_exposure_percent",
                       "paired_sample_count", "average_hold_days"):
        metric = metrics[identifier]
        assert metric["count_basis"] == "paired_net_slices", identifier
        assert metric["sample_basis"] == "paired_net_slices", identifier
        assert metric["sample_size"] == 11, identifier
    # A resolved POLICY figure is not a sample and stays `not_applicable`.
    for identifier in ("orphan_threshold_days", "orphan_threshold_median_days"):
        assert metrics[identifier]["count_basis"] == "not_applicable", identifier
        assert metrics[identifier]["sample_size"] is None, identifier

    # (3) Values, costs charged once per leg, and the currency that travels with an
    #     amount. `net_excluding_orphans` is the paired total here because no slice
    #     was marked -- the summary's own `net_profit` label is a different series
    #     and is deliberately not asserted equal to it.
    paired_net = sum(
        trade.profit + trade.commission + trade.swap for trade in pricing.trades
    )
    assert metrics["net_excluding_orphans"]["value"] == pytest.approx(paired_net)
    assert metrics["net_excluding_orphans"]["currency"] == "USD"
    assert metrics["net_attributed_to_orphans"]["currency"] == "USD"
    assert metrics["recorded_cost_total"]["currency"] == "USD"
    legs = [item for item in report.deals if item.type.strip().casefold() != "balance"]
    assert len(legs) == 21
    assert metrics["recorded_commission_total"]["value"] == pytest.approx(
        sum(item.commission for item in legs)
    )
    assert metrics["recorded_swap_total"]["value"] == pytest.approx(
        sum(item.swap for item in legs)
    )
    assert metrics["recorded_cost_total"]["value"] == pytest.approx(
        sum(item.commission + item.swap for item in legs)
    )
    assert metrics["recorded_cost_total"]["value"] == pytest.approx(
        metrics["recorded_commission_total"]["value"]
        + metrics["recorded_swap_total"]["value"]
    )

    # (4) Reasons are the derivation's own; a measured zero is not a refusal.
    for identifier in ("orphan_count", "orphan_days", "net_attributed_to_orphans",
                       "paired_sample_count", "net_excluding_orphans"):
        assert metrics[identifier]["reason"] == "reused_rtb_derivation", identifier
    assert metrics["orphan_threshold_days"]["reason"] == "reused_rtb_derivation"


# --------------------------------------------------------------------------- #
# Concurrent writers: one committed extension, never two and never a dangling row
# --------------------------------------------------------------------------- #


def test_concurrent_identical_extension_writes_converge_on_one_row(tmp_path: Path) -> None:
    """Two INDEPENDENT connections race the same identity behind a barrier.

    Both payloads describe the same evidence and differ only in the creation
    timestamp a retried dispatch would carry, so whichever transaction commits
    first wins and the other must recognize it as the same evidence: one row, one
    `created=True`, and the FIRST creation timestamp preserved. Real threads over
    real `BEGIN IMMEDIATE` serialization, not a sequential imitation.
    """
    path = tmp_path / "race.db"
    setup = db.connect(path)
    run = _run(setup, suffix="race-identical")
    created = _ingest(run, TWO_DEALS)
    setup.close()

    writes = [
        _write(run, TWO_DEALS, created_at=NOW),
        _write(run, TWO_DEALS, created_at=NOW + timedelta(hours=5)),
    ]
    barrier = threading.Barrier(2)
    outcomes: list[tuple] = []
    failures: list[BaseException] = []

    def write(payload: SnapshotWrite) -> None:
        # Each thread owns its OWN connection (`check_same_thread=False`), which is
        # also how the MCP server's worker threads use `db.connect`.
        conn = db.connect(path, check_same_thread=False)
        try:
            barrier.wait(timeout=60)
            with db.transaction(conn):
                outcomes.append(record_snapshot(
                    conn, backtest_id=created.backtest_id,
                    candidate_db_id=run.candidate_db_id, recorded_at_utc=RECORDED,
                    write=payload, expected_stage="in-sample",
                ))
        except BaseException as error:  # noqa: BLE001 -- recorded, then re-reported
            failures.append(error)
        finally:
            conn.close()

    threads = [threading.Thread(target=write, args=(payload,)) for payload in writes]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)

    assert failures == []
    assert len(outcomes) == 2
    assert sorted(is_new for _record, is_new in outcomes) == [False, True]
    winner = next(record for record, is_new in outcomes if is_new)
    replayed = next(record for record, is_new in outcomes if not is_new)
    # The replay is the SAME row, and the first writer's creation timestamp -- not
    # the retry's -- is what the database holds.
    assert replayed.id == winner.id
    assert replayed.snapshot_created_at_utc == winner.snapshot_created_at_utc
    assert winner.snapshot_created_at_utc in {
        "2026-09-30T12:00:00Z", "2026-09-30T17:00:00Z",
    }

    reopened = db.connect(path)
    try:
        rows = snapshot_identity_rows(reopened, created.backtest_id)
        assert len(rows) == 1
        assert rows[0].id == winner.id
        assert rows[0].snapshot_created_at_utc == winner.snapshot_created_at_utc
        assert rows[0].raw_report == TWO_DEALS
        assert snapshot_projection(reopened, created.backtest_id)["available"] is True
    finally:
        reopened.close()


class _EmptyCursor:
    def fetchone(self) -> None:
        return None


class _BlindIdentityPreRead:
    """A connection whose extension-identity pre-read is blind exactly once.

    `record_snapshot`'s idempotency check is a check-then-act OPTIMIZATION; the
    `UNIQUE` index is the actual guarantee, and the branch a genuinely concurrent
    writer reaches is its `sqlite3.IntegrityError` handler. Hiding the pre-read for
    one call reproduces that branch deterministically instead of hoping a thread
    schedule lands inside the window -- the handler's own re-read then runs against
    the real connection.
    """

    def __init__(self, real: sqlite3.Connection) -> None:
        self._real = real
        self.blinded = 0

    def execute(self, statement: str, parameters: tuple = ()) -> object:  # type: ignore[type-arg]
        # The identity pre-read, matched by SHAPE rather than by the exact predicate
        # text, so a change to the identity columns cannot silently stop blinding it
        # (which would leave the race branch below unexercised while still passing).
        if self.blinded == 0 and statement.startswith("SELECT") and all(
            fragment in statement
            for fragment in ("FROM backtest_snapshots WHERE ", "candidate_id=?",
                             "backtest_id=?", "stage=?")
        ):
            self.blinded = 1
            return _EmptyCursor()
        return self._real.execute(statement, parameters)

    def __getattr__(self, name: str) -> object:
        return getattr(self._real, name)


def test_a_duplicate_extension_race_is_a_no_op_not_a_second_row(tmp_path: Path) -> None:
    """The unique-index conflict path re-reads and converges on the FIRST row."""
    conn = _open(tmp_path)
    run = _run(conn, suffix="race-unique")
    first = _ingest(run, TWO_DEALS, snapshot=_write(run, TWO_DEALS))
    original = snapshot_identity_rows(conn, first.backtest_id)[0]

    blind = _BlindIdentityPreRead(conn)
    record, is_new = record_snapshot(
        blind, backtest_id=first.backtest_id, candidate_db_id=run.candidate_db_id,
        recorded_at_utc="2026-10-01T00:00:00Z",
        write=_write(run, TWO_DEALS, created_at=NOW + timedelta(days=1)),
        expected_stage="in-sample",
    )
    assert blind.blinded == 1
    assert is_new is False
    assert record.id == original.id
    assert record.snapshot_created_at_utc == original.snapshot_created_at_utc
    assert record.recorded_at_utc == original.recorded_at_utc
    rows = snapshot_identity_rows(conn, first.backtest_id)
    assert len(rows) == 1 and rows[0].raw_report == TWO_DEALS


def test_a_conflicting_extension_race_is_refused_without_a_dangling_row(tmp_path: Path) -> None:
    """A concurrent DIFFERENT payload for one identity is refused, not overwritten."""
    conn = _open(tmp_path)
    run = _run(conn, suffix="race-conflict")
    raw = raw_report((deal(2, "in"), deal(3, "out")))
    first = _ingest(run, raw, snapshot=_write(run, raw))
    original = snapshot_identity_rows(conn, first.backtest_id)[0]

    blind = _BlindIdentityPreRead(conn)
    with pytest.raises(SnapshotConflictError):
        record_snapshot(
            blind, backtest_id=first.backtest_id, candidate_db_id=run.candidate_db_id,
            recorded_at_utc=RECORDED,
            write=_write(run, raw, configured_start="2024-01-01T00:00:00Z"),
            expected_stage="in-sample",
        )
    assert blind.blinded == 1
    rows = snapshot_identity_rows(conn, first.backtest_id)
    assert len(rows) == 1
    assert rows[0].id == original.id
    assert rows[0].raw_report == raw
    assert rows[0].snapshot_content_sha256 == original.snapshot_content_sha256
