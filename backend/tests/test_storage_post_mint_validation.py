"""Offline synthetic storage admission, not native or financial proof."""
from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import pytest

from rtb.mission import MissionExecutionBudgetKind, MissionExecutionBudgetLimits
from rtb.storage import db, schema
from rtb.storage.missions import MissionRepository
from rtb.storage.post_mint_validation import (
    PostMintValidationRepository,
    ReservationState,
    SubjectSnapshot,
)
from tests.test_strategy_library_publication import _published
from tests.test_unattended_mission_budgets import _active_mission, _reserve

NOW = datetime(2026, 10, 19, tzinfo=UTC)
SHA = "c" * 64


@pytest.fixture
def store(tmp_path):
    # Actual publication/mint repository shapes; external compiler/tester are
    # the publication fixture's fakes. No real SDK or authority key is used.
    path = tmp_path / "synthetic.db"
    conn, coordinator, mission = _active_mission(
        path, limits=MissionExecutionBudgetLimits(model1_dispatches=3, wall_clock_seconds=60),
    )
    for ordinal in range(3):
        assert _reserve(coordinator, mission.mission_id,
                        MissionExecutionBudgetKind.MODEL1, ordinal).reserved
    _, publication = _published(conn, tmp_path)
    candidate_row, campaign_row = conn.execute(
        "SELECT id,campaign_id FROM candidates WHERE candidate_id=?", (publication.candidate_id,),
    ).fetchone()
    campaign_id = conn.execute("SELECT campaign_id FROM campaigns WHERE id=?",
                               (campaign_row,)).fetchone()[0]
    # A schema-valid v1 profile stub proves FK/identity binding only, not native
    # provenance or eligibility. U2 must resolve the real captured profile.
    profile_id = conn.execute(
        "INSERT INTO tester_execution_profiles(schema_version,model,profile_json,"
        "profile_sha256,recorded_at_utc) VALUES(1,4,'{}',?,?) RETURNING id",
        (SHA, "2026-01-01T00:00:00Z"),
    ).fetchone()[0]
    conn.execute("INSERT INTO campaign_execution_profiles(campaign_id,profile_id,recorded_at_utc) "
                 "VALUES(?,?,?)", (campaign_row, profile_id, "2026-01-01T00:00:00Z"))
    request_id = conn.execute(
        "INSERT INTO research_requests(request_id,campaign_id,original_instruction,"
        "instruction_sha256,normalized_request_json,assumptions_json,ambiguities_json,"
        "provider_metadata_json,execution_mode,stage,created_at_utc,updated_at_utc) "
        "VALUES('synthetic-request',?,'fixture',?,'{}','[]','[]','{}','AUTOMATIC',"
        "'REQUEST_VALIDATED','2026-01-01T00:00:00Z','2026-01-01T00:00:00Z') RETURNING id",
        (campaign_row, SHA),
    ).fetchone()[0]
    MissionRepository(conn).bind_authorization(mission.mission_id, campaign_row, request_id)
    version = conn.execute("SELECT provenance_sha256,source_sha256 FROM strategy_library_versions "
                           "WHERE version_id=?", (publication.version_id,)).fetchone()
    subject = SubjectSnapshot(
        publication.version_id, version[0], mission.mission_id, campaign_row, campaign_id,
        publication.design_id, candidate_row, publication.candidate_id, profile_id, SHA,
        "2025-01-01", "2025-02-01", 1, version[1], SHA, SHA, SHA, SHA,
    )
    yield conn, PostMintValidationRepository(conn), subject, path
    conn.close()


def issue(repo, subject, **changes):
    kwargs = dict(subject=subject, actor="operator", idempotency_key="approval-001", now_utc=NOW,
                  expires_at_utc=NOW + timedelta(minutes=10), total_wall_seconds=120,
                  runtime_seconds=60, capture_bytes=1024)
    kwargs.update(changes)
    return repo.issue(**kwargs)


def reserve(repo, grant, subject, **changes):
    kwargs = dict(current_verified_subject=subject, execution_intent={"purpose": "smoke"},
                  now_utc=NOW, runtime_seconds=60, capture_bytes=1024)
    kwargs.update(changes)
    return repo.reserve(grant.grant_id, **kwargs)


def old_history(conn):
    return {table: conn.execute(f"SELECT rowid,* FROM {table} ORDER BY rowid").fetchall()
            for table in ("unattended_missions", "unattended_mission_budget_reservations",
                          "unattended_mission_transitions", "unattended_mission_effects")}


def test_expired_spent_historical_mission_is_unchanged_and_one_use_stays_spent(store):
    conn, repo, subject, _ = store
    before = old_history(conn)
    grant = issue(repo, subject)
    assert grant.deadline_utc == NOW + timedelta(seconds=120)
    created = reserve(repo, grant, subject)
    assert created.state is ReservationState.CREATED
    # Simulated caller loss/uncertainty has no storage operation to refund.
    replay = reserve(repo, grant, subject, now_utc=NOW + timedelta(days=1))
    assert replay.state is ReservationState.REPLAYED
    assert replay.reservation_id == created.reservation_id
    assert replay.reserved_at_utc == NOW
    assert old_history(conn) == before
    assert len(before["unattended_mission_budget_reservations"]) == 3
    assert issue(repo, subject, now_utc=NOW + timedelta(days=1)) == grant
    assert conn.execute("SELECT count(*) FROM post_mint_validation_reservations").fetchone() == (1,)


@pytest.mark.parametrize("change", [
    {"actor": "other"}, {"expires_at_utc": NOW + timedelta(minutes=9)},
    {"total_wall_seconds": 121}, {"runtime_seconds": 59}, {"capture_bytes": 2048},
])
def test_idempotency_mismatch_refuses_without_mutation(store, change):
    conn, repo, subject, _ = store
    issue(repo, subject)
    before = conn.serialize()
    with pytest.raises(ValueError):
        issue(repo, subject, **change)
    assert conn.serialize() == before


@pytest.mark.parametrize(("field", "value"), [
    ("runtime_seconds", True), ("runtime_seconds", 0), ("runtime_seconds", -1),
    ("runtime_seconds", 3601), ("runtime_seconds", "60"), ("runtime_seconds", float("nan")),
    ("total_wall_seconds", float("inf")), ("total_wall_seconds", -1),
    ("total_wall_seconds", 10**400), ("runtime_seconds", 10**400),
    ("total_wall_seconds", True), ("total_wall_seconds", 59),
    ("capture_bytes", True), ("capture_bytes", 1.5), ("capture_bytes", 0),
    ("capture_bytes", 134217729), ("actor", ""), ("actor", " operator"),
    ("idempotency_key", "../path"), ("now_utc", datetime(2026, 10, 19)),
    ("expires_at_utc", NOW), ("expires_at_utc", "2026-10-20T00:00:00Z"),
    ("now_utc", NOW.replace(fold=1)),
    ("now_utc", NOW.astimezone(timezone(timedelta(hours=1)))),
])
def test_strict_grant_inputs_refuse_before_writes(store, field, value):
    conn, repo, subject, _ = store
    before = conn.serialize()
    with pytest.raises((ValueError, TypeError)):
        issue(repo, subject, **{field: value})
    assert conn.serialize() == before


@pytest.mark.parametrize(("field", "value"), [
    ("smoke_minimum", True), ("smoke_minimum", 0), ("profile_id", "1"),
    ("ex5_sha256", "A" * 64), ("from_date", "2025-2-01"), ("to_date", "2024-01-01"),
    ("design_id", "C:/path"), ("generation_attempt_id", "bad"),
])
def test_subject_types_and_dates_are_strict(store, field, value):
    _, _, subject, _ = store
    with pytest.raises(ValueError):
        replace(subject, **{field: value})


@pytest.mark.parametrize("field", ["version_id", "provenance_sha256", "profile_sha256",
                                   "candidate_id", "campaign_id", "design_id",
                                   "instrumented_source_sha256", "authored_source_sha256",
                                   "ex5_sha256", "compile_receipt_sha256", "kernel_sha256",
                                   "from_date", "to_date", "smoke_minimum"])
def test_drift_cannot_consume(store, field):
    conn, repo, subject, _ = store
    grant = issue(repo, subject)
    value = ("b" * 64 if field.endswith("sha256") else
             2 if field == "smoke_minimum" else
             "2025-01-02" if field == "from_date" else
             "2025-02-02" if field == "to_date" else "foreign")
    before = conn.serialize()
    with pytest.raises(ValueError):
        reserve(repo, grant, replace(subject, **{field: value}))
    assert conn.serialize() == before


@pytest.mark.parametrize("field", ["version_id", "provenance_sha256", "profile_sha256",
                                   "candidate_id", "campaign_id", "design_id", "mission_id",
                                   "authored_source_sha256", "generation_attempt_id"])
def test_issue_validates_real_linked_rows_not_decorative_foreign_keys(store, field):
    conn, repo, subject, _ = store
    before = conn.serialize()
    value = "b" * 64 if field.endswith("sha256") or field == "generation_attempt_id" else "foreign"
    with pytest.raises(sqlite3.IntegrityError):
        issue(repo, replace(subject, **{field: value}))
    assert conn.serialize() == before


@pytest.mark.parametrize("elapsed", [-1, 60, 60.000001, 121])
def test_remaining_runtime_includes_preparation_and_allows_exact_fit(store, elapsed):
    conn, repo, subject, _ = store
    grant = issue(repo, subject)
    before = conn.serialize()
    if elapsed == 60:
        assert reserve(repo, grant, subject, now_utc=NOW + timedelta(seconds=elapsed)).state \
            is ReservationState.CREATED
    else:
        with pytest.raises(ValueError):
            reserve(repo, grant, subject, now_utc=NOW + timedelta(seconds=elapsed))
        assert conn.serialize() == before


def test_explicit_expiry_caps_wall_and_replays_do_not_renew(store):
    _, repo, subject, _ = store
    grant = issue(repo, subject, expires_at_utc=NOW + timedelta(seconds=90))
    assert grant.deadline_utc == NOW + timedelta(seconds=90)
    assert issue(repo, subject, expires_at_utc=grant.expires_at_utc,
                 now_utc=NOW + timedelta(seconds=20)) == grant
    with pytest.raises(ValueError):
        reserve(repo, grant, subject, now_utc=NOW + timedelta(seconds=31))


@pytest.mark.parametrize("change", [
    {"runtime_seconds": 59}, {"runtime_seconds": 61}, {"capture_bytes": 1025},
    {"runtime_seconds": True}, {"capture_bytes": True},
    {"execution_intent": {"bad": float("nan")}}, {"execution_intent": {1: "coerced"}},
    {"execution_intent": {"source": "C:/caller/path"}},
    {"execution_intent": {"bad": float("inf")}},
])
def test_reservation_refusal_spends_nothing(store, change):
    conn, repo, subject, _ = store
    grant = issue(repo, subject)
    before = conn.serialize()
    with pytest.raises(ValueError):
        reserve(repo, grant, subject, **change)
    assert conn.serialize() == before
    assert reserve(repo, grant, subject).state is ReservationState.CREATED


def test_intent_order_is_canonical_and_changed_intent_never_reuses(store):
    conn, repo, subject, _ = store
    grant = issue(repo, subject)
    first = reserve(repo, grant, subject, execution_intent={"a": 1, "b": 2})
    assert reserve(repo, grant, subject, execution_intent={"b": 2, "a": 1}).state \
        is ReservationState.REPLAYED
    with pytest.raises(ValueError):
        reserve(repo, grant, subject, execution_intent={"a": 2})
    assert conn.execute("SELECT reservation_id FROM post_mint_validation_reservations").fetchone() \
        == (first.reservation_id,)


def test_two_connections_create_exactly_one_committed_reservation(store):
    _, repo, subject, path = store
    grant = issue(repo, subject)

    def attempt(_):
        conn = db.connect(path)
        try:
            return reserve(PostMintValidationRepository(conn), grant, subject)
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))
    assert sorted(r.state.value for r in results) == ["created", "replayed_spent"]
    assert len({r.reservation_id for r in results}) == 1


@pytest.mark.parametrize("table", ["post_mint_validation_grants",
                                   "post_mint_validation_reservations"])
@pytest.mark.parametrize("attack", ["update", "delete", "replace_pk", "replace_rowid",
                                    "raw_insert"])
def test_write_authority_and_immutable_history(store, table, attack):
    conn, repo, subject, _ = store
    grant = issue(repo, subject)
    reserve(repo, grant, subject)
    columns = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    row = conn.execute(f"SELECT rowid,{','.join(columns)} FROM {table}").fetchone()
    before = conn.serialize()
    with pytest.raises(sqlite3.DatabaseError, match="immutable|authority"):
        with schema.mission_write_authority(conn) if attack != "raw_insert" else nullcontext():
            if attack == "update":
                conn.execute(f"UPDATE {table} SET {columns[0]}={columns[0]}")
            elif attack == "delete":
                conn.execute(f"DELETE FROM {table}")
            else:
                values = list(row[1:])
                if attack == "replace_rowid":
                    values[0] = "different-primary"
                    values[columns.index("idempotency_key" if table.endswith("grants")
                                         else "grant_id")] = "different-unique"
                if attack == "raw_insert":
                    values[0] = "unauthorized"
                    if table.endswith("grants"):
                        values[columns.index("idempotency_key")] = "unauthorized-new-key"
                    else:
                        other = issue(repo, subject, idempotency_key="other-grant")
                        values[columns.index("grant_id")] = other.grant_id
                        before = conn.serialize()
                names = (["rowid"] if attack == "replace_rowid" else []) + columns
                values = ([row[0]] if attack == "replace_rowid" else []) + values
                conn.execute(f"INSERT OR REPLACE INTO {table}({','.join(names)}) "
                             f"VALUES({','.join('?' for _ in values)})", values)
    assert conn.serialize() == before


def test_durable_admission_refuses_uncommitted_outer_transaction(store):
    conn, repo, subject, _ = store
    conn.execute("BEGIN IMMEDIATE")
    with pytest.raises(ValueError, match="durable"):
        issue(repo, subject)
    conn.rollback()
    grant = issue(repo, subject)
    conn.execute("BEGIN IMMEDIATE")
    with pytest.raises(ValueError, match="durable"):
        reserve(repo, grant, subject)
    conn.rollback()
    assert reserve(repo, grant, subject).state is ReservationState.CREATED


@pytest.mark.parametrize(("column", "value"), [
    ("runtime_seconds", 3601), ("runtime_seconds", 0), ("capture_bytes", 134217729),
    ("capture_bytes", 0), ("total_wall_seconds", float("inf")),
    ("stage", "FINAL_OOS"), ("model", "MODEL4"), ("max_dispatches", 2),
    ("expires_at_utc", "invalid"), ("deadline_utc", "invalid"),
])
def test_database_checks_cannot_widen_frozen_policy(store, column, value):
    conn, repo, subject, _ = store
    issue(repo, subject)
    columns = [r[1] for r in conn.execute("PRAGMA table_info(post_mint_validation_grants)")]
    values = list(conn.execute("SELECT " + ",".join(columns) +
                              " FROM post_mint_validation_grants").fetchone())
    values[columns.index("grant_id")] = "other"
    values[columns.index("idempotency_key")] = "other"
    values[columns.index(column)] = value
    before = conn.serialize()
    with pytest.raises(sqlite3.IntegrityError):
        with schema.mission_write_authority(conn):
            conn.execute("INSERT INTO post_mint_validation_grants(" + ",".join(columns) +
                         ") VALUES(" + ",".join("?" for _ in values) + ")", values)
    assert conn.serialize() == before


def test_reservation_foreign_key_one_use_and_rollback_safety(store):
    conn, repo, subject, _ = store
    grant = issue(repo, subject)
    with schema.mission_write_authority(conn), pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO post_mint_validation_reservations VALUES(?,?,?,?,?,?)",
                     ("foreign", "missing", "{}", "2026-10-19T00:00:00Z", 60, 1024))
    # Refuse SQLite insertion after entering the repository's transaction.
    conn.set_authorizer(lambda action, table, *_:
                        sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_INSERT
                        and table == "post_mint_validation_reservations" else sqlite3.SQLITE_OK)
    try:
        with pytest.raises(sqlite3.DatabaseError):
            reserve(repo, grant, subject)
    finally:
        conn.set_authorizer(None)
    assert not conn.in_transaction
    first = reserve(repo, grant, subject)
    with (schema.mission_write_authority(conn),
          pytest.raises(sqlite3.IntegrityError, match="immutable")):
        conn.execute("INSERT INTO post_mint_validation_reservations VALUES(?,?,?,?,?,?)",
                     ("second", grant.grant_id, "{}", "2026-10-19T00:00:00Z", 60, 1024))
    assert reserve(repo, grant, subject).reservation_id == first.reservation_id


def test_storage_limits_align_with_actual_tester_limits_without_import_coupling(store):
    import ast
    from pathlib import Path

    from rtb.flow.run_limits import TesterRunLimits

    _, repo, subject, _ = store
    grant = issue(repo, subject, runtime_seconds=3600, total_wall_seconds=7200,
                  expires_at_utc=NOW + timedelta(hours=3), capture_bytes=134217728)
    limits = TesterRunLimits(timeout_seconds=grant.runtime_seconds,
                             capture_limit_bytes=grant.capture_bytes)
    assert limits.timeout_seconds == 3600
    assert limits.capture_limit_bytes == 134217728
    tree = ast.parse(Path("backend/src/rtb/storage/post_mint_validation.py").read_bytes())
    imports = [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert all(not name.startswith(("rtb.flow", "rtb.tester", "rtb.mcp"))
               for name in imports if name)


@pytest.mark.parametrize("autocommit", [True, False])
@pytest.mark.parametrize("changed_after_construction", [False, True])
@pytest.mark.parametrize("operation", ["issue", "reserve"])
def test_autocommit_unsupported_modes_refuse_before_any_write(
    store, autocommit, changed_after_construction, operation,
):
    _, canonical_repo, subject, path = store
    grant = issue(canonical_repo, subject)
    initial = sqlite3.LEGACY_TRANSACTION_CONTROL if changed_after_construction else autocommit
    conn = sqlite3.connect(path, autocommit=initial, isolation_level=None)
    schema.register_sqlite_functions(conn)
    repo = PostMintValidationRepository(conn)
    if changed_after_construction:
        conn.autocommit = autocommit
    mutations = []

    def observe(action, *args):
        if action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE,
                      sqlite3.SQLITE_DELETE, sqlite3.SQLITE_TRANSACTION):
            mutations.append((action, args))
        return sqlite3.SQLITE_OK

    conn.set_authorizer(observe)
    try:
        assert repo.get(grant.grant_id) == grant  # Readback grants no new authority.
        with pytest.raises(ValueError, match="LEGACY_TRANSACTION_CONTROL"):
            if operation == "issue":
                issue(repo, subject, idempotency_key="must-not-be-issued")
            else:
                reserve(repo, grant, subject)
        assert mutations == []
    finally:
        conn.close()  # True-mode uncommitted writes must never become authority.
    observer = sqlite3.connect(path)
    try:
        assert observer.execute("SELECT count(*) FROM post_mint_validation_grants").fetchone() \
            == (1,)
        assert observer.execute(
            "SELECT count(*) FROM post_mint_validation_reservations"
        ).fetchone() == (0,)
    finally:
        observer.close()
    assert reserve(canonical_repo, grant, subject).state is ReservationState.CREATED


@pytest.mark.parametrize("isolation_level", [None, ""])
def test_autocommit_legacy_commit_is_visible_and_close_cannot_create_second_use(
    store, isolation_level,
):
    _, _, subject, path = store
    conn = sqlite3.connect(path, autocommit=sqlite3.LEGACY_TRANSACTION_CONTROL,
                           isolation_level=isolation_level)
    schema.register_sqlite_functions(conn)
    repo = PostMintValidationRepository(conn)
    try:
        grant = issue(repo, subject)
        assert not conn.in_transaction
        first = reserve(repo, grant, subject)
        assert first.state is ReservationState.CREATED
        assert not conn.in_transaction
        observer = sqlite3.connect(path)
        try:
            assert observer.execute(
                "SELECT reservation_id FROM post_mint_validation_reservations WHERE grant_id=?",
                (grant.grant_id,),
            ).fetchone() == (first.reservation_id,)
        finally:
            observer.close()
    finally:
        conn.close()
    reopened = db.connect(path)
    try:
        replay = reserve(PostMintValidationRepository(reopened), grant, subject)
        assert replay.state is ReservationState.REPLAYED
        assert replay.reservation_id == first.reservation_id
        assert not reopened.in_transaction
    finally:
        reopened.close()
