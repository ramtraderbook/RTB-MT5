"""Tests for the read-only `rtb.api` FastAPI app (change
`phase-8a-web-api`, PR1, spec `web-api`).

Uses `TestClient` over a TMP-FILE SQLite database (never `:memory:` --
`rtb.api.deps.get_conn`'s per-request connection lifecycle opens/closes
a fresh connection to `settings.db_path` on every request, so an
in-memory database would be wiped between the seed connection and every
request connection)."""

from __future__ import annotations

import json
import logging
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings, ApiSettingsPathError, get_conn
from rtb.storage import db
from rtb.storage.audits import AuditResultRepository
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    OptimizationResultRepository,
    SensitivityResultRepository,
    WalkForwardResultRepository,
)
from rtb.storage.schema import latest_version
from tests.test_storage_lists import _setup_approved_package

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}


def _make_settings(tmp_path: Path) -> ApiSettings:
    return ApiSettings(
        db_path=tmp_path / "rtb.db",
        registry_path=tmp_path / "terminals.yaml",
    )


def _seed_campaign(conn: sqlite3.Connection, suffix: str):
    return CampaignRepository(conn).create(
        campaign_id=f"camp_{suffix}",
        spec_json=json.dumps({"strategy": suffix}),
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _seed_candidate(conn: sqlite3.Connection, campaign_id: int, suffix: str):
    return CandidateRepository(conn).create(
        campaign_id=campaign_id,
        candidate_id=f"cand_{suffix}",
        params_json=json.dumps({"period": 14}),
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
    )


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "rtb.db"
    conn = db.connect(path)
    try:
        campaign = _seed_campaign(conn, "one")
        _seed_candidate(conn, campaign.id, "one")
        conn.commit()
    finally:
        conn.close()
    return path


@pytest.fixture
def client(db_path: Path, tmp_path: Path) -> TestClient:
    settings = ApiSettings(db_path=db_path, registry_path=tmp_path / "terminals.yaml")
    return TestClient(create_app(settings), base_url="http://127.0.0.1")


def test_request_connection_survives_fastapi_worker_thread_handoff(db_path: Path) -> None:
    """FastAPI may enter, execute, and finalize a sync dependency on different workers."""
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=ApiSettings(
        db_path=db_path, registry_path=db_path.with_suffix(".yaml")
    ))))
    dependency = get_conn(request)  # type: ignore[arg-type]

    def finish() -> None:
        with pytest.raises(StopIteration):
            next(dependency)

    with ThreadPoolExecutor(max_workers=1) as worker:
        conn = worker.submit(next, dependency).result()
        assert conn.execute("SELECT 1").fetchone() == (1,)
        worker.submit(finish).result()


class TestApiSettingsPathValidation:
    """`phase-8-consolidated-audit` C1, at the `ApiSettings` level (see
    `TestEntrypointRefusesMissingPaths` in `test_api_read.py`'s sibling
    `test_api_audit.py` for the `python -m rtb.api` entrypoint that calls
    this). `validate_paths()` is the explicit STARTUP gate that stops a
    mistyped `--db` from being silently CREATED by `sqlite3.connect()` on
    the first request."""

    def test_absent_db_path_is_rejected_and_no_file_is_created(self, tmp_path: Path) -> None:
        settings = _make_settings(tmp_path)  # neither path exists yet

        with pytest.raises(ApiSettingsPathError) as excinfo:
            settings.validate_paths()

        assert "db_path" in str(excinfo.value)
        assert list(tmp_path.glob("rtb.db*")) == []

    def test_absent_registry_path_is_rejected(self, tmp_path: Path) -> None:
        conn = db.connect(tmp_path / "rtb.db")
        conn.close()
        settings = _make_settings(tmp_path)

        with pytest.raises(ApiSettingsPathError) as excinfo:
            settings.validate_paths()

        assert "registry_path" in str(excinfo.value)

    def test_a_directory_is_not_an_acceptable_path(self, tmp_path: Path) -> None:
        (tmp_path / "rtb.db").mkdir()
        (tmp_path / "terminals.yaml").touch()
        settings = _make_settings(tmp_path)

        with pytest.raises(ApiSettingsPathError) as excinfo:
            settings.validate_paths()

        assert "not a file" in str(excinfo.value)

    def test_existing_but_empty_database_is_accepted(self, tmp_path: Path) -> None:
        """Existence, never emptiness: a freshly-migrated database with
        no campaigns yet is a completely normal thing to serve, and must
        stay indistinguishable from "no data recorded yet". Only a path
        that does not exist at all is an operator error.

        `phase-8-round2` C1 tightened the `--db` check from "exists" to
        "exists AND is really an RTB database", and this test is the
        boundary that tightening must not cross: an already-migrated,
        data-EMPTY database (and an empty-but-parseable registry) still
        starts the server."""
        conn = db.connect(tmp_path / "rtb.db")
        conn.close()
        (tmp_path / "terminals.yaml").touch()

        _make_settings(tmp_path).validate_paths()  # must not raise

    def test_construction_alone_never_validates(self, tmp_path: Path) -> None:
        """The check is deliberately NOT a `__post_init__` invariant:
        in-process consumers legitimately build `ApiSettings` against
        paths that do not exist yet -- every read-endpoint client in this
        module points at a `registry_path` that is never written at all,
        because no read endpoint loads the registry. Only the long-lived
        `python -m rtb.api` server, which is the thing that can silently
        create a phantom database, calls `validate_paths()`."""
        settings = _make_settings(tmp_path)  # no exception at construction

        assert not Path(settings.db_path).exists()
        assert not Path(settings.registry_path).exists()


class TestDatabaseContentValidation:
    """`phase-8-round2` C1: an existing FILE is not the same thing as an
    existing DATABASE.

    Executed proof of the hole this closes: a 0-byte file at the `--db`
    path passed the previous existence-only gate (it exists, and it is a
    file), and `rtb.storage.db.connect()` then silently migrated it -- a
    probe observed 15 tables created at `user_version` 14. The operator
    got back exactly the fail-open experience C1 was written to kill: a
    brand-new empty database presented as the real one, answering 200
    `[]` from every list endpoint.

    Each test below pins ONE refused condition AND the message that names
    it, because the conditions call for different operator actions."""

    @pytest.fixture
    def registry(self, tmp_path: Path) -> Path:
        """A valid (empty, zero-terminal) registry, so every failure in
        this class is unambiguously attributable to `--db`."""
        path = tmp_path / "terminals.yaml"
        path.write_text("terminals: []\n", encoding="utf-8")
        return path

    def test_zero_byte_file_is_refused_and_is_not_migrated(
        self, tmp_path: Path, registry: Path
    ) -> None:
        db_file = tmp_path / "rtb.db"
        db_file.touch()

        with pytest.raises(ApiSettingsPathError) as excinfo:
            _make_settings(tmp_path).validate_paths()

        message = str(excinfo.value)
        assert "db_path" in message
        assert "0 bytes" in message
        # The gate must not have done what `db.connect()` would have.
        assert db_file.stat().st_size == 0
        assert list(tmp_path.glob("rtb.db-*")) == []

    def test_refusal_points_at_the_init_db_command(
        self, tmp_path: Path, registry: Path
    ) -> None:
        """`phase-8-round2` C3: a refusal the operator cannot act on is
        half a fix. Every `--db` refusal names the shipped remedy."""
        (tmp_path / "rtb.db").touch()

        with pytest.raises(ApiSettingsPathError) as excinfo:
            _make_settings(tmp_path).validate_paths()

        assert "--init-db" in str(excinfo.value)

    def test_non_sqlite_file_is_refused(self, tmp_path: Path, registry: Path) -> None:
        (tmp_path / "rtb.db").write_bytes(b"this is somebody else's file, not a database")

        with pytest.raises(ApiSettingsPathError) as excinfo:
            _make_settings(tmp_path).validate_paths()

        assert "not a SQLite database file" in str(excinfo.value)

    def test_sqlite_file_without_the_rtb_schema_is_refused(
        self, tmp_path: Path, registry: Path
    ) -> None:
        """A real SQLite database that is not THIS project's. It has a
        valid header and is perfectly readable, so only a schema check
        can tell it apart -- and serving it would migrate the RTB schema
        into somebody else's database on the first request."""
        conn = sqlite3.connect(str(tmp_path / "rtb.db"))
        conn.execute("CREATE TABLE somebody_elses_data (id INTEGER)")
        conn.commit()
        conn.close()

        with pytest.raises(ApiSettingsPathError) as excinfo:
            _make_settings(tmp_path).validate_paths()

        message = str(excinfo.value)
        assert "no RTB schema" in message
        assert "user_version = 0" in message

    def test_database_from_a_newer_build_is_refused(
        self, tmp_path: Path, registry: Path
    ) -> None:
        """Same failure CLASS as a corrupt registry: migrations are
        forward-only, so `apply_migrations()` would raise
        `SchemaDowngradeError` on every single request. Say it once, at
        startup, instead."""
        db_file = tmp_path / "rtb.db"
        conn = db.connect(db_file)
        conn.execute(f"PRAGMA user_version = {latest_version() + 1}")
        conn.close()

        with pytest.raises(ApiSettingsPathError) as excinfo:
            _make_settings(tmp_path).validate_paths()

        message = str(excinfo.value)
        assert f"schema version {latest_version() + 1}" in message
        assert "forward-only" in message

    def test_a_real_database_is_still_accepted(self, tmp_path: Path, registry: Path) -> None:
        """Non-vacuity guard for every test above: the content checks
        must reject only files that were never an RTB database."""
        conn = db.connect(tmp_path / "rtb.db")
        conn.close()

        _make_settings(tmp_path).validate_paths()  # must not raise


class TestRegistryLoadValidation:
    """`phase-8-round2` C2: a startup gate that only checks existence and
    file-ness defeats its own purpose.

    Executed proof of the hole this closes: a malformed `terminals.yaml`
    passed the previous gate, and `rtb.api.deps.get_registry`'s
    per-request `load_registry()` then raised a PyYAML `ParserError`
    while HANDLING A REQUEST -- so the operator discovered the corrupt
    file one failed audit at a time instead of once at startup. The check
    now runs the REAL loader; anything the loader rejects, this rejects."""

    @pytest.fixture
    def db_file(self, tmp_path: Path) -> Path:
        """A valid database, so every failure here is unambiguously
        attributable to `--registry`."""
        path = tmp_path / "rtb.db"
        db.connect(path).close()
        return path

    def test_unparseable_yaml_is_refused_at_startup(
        self, tmp_path: Path, db_file: Path
    ) -> None:
        (tmp_path / "terminals.yaml").write_text(
            "terminals: [\n  - id: darwinex_demo\n", encoding="utf-8"
        )

        with pytest.raises(ApiSettingsPathError) as excinfo:
            _make_settings(tmp_path).validate_paths()

        message = str(excinfo.value)
        assert "registry_path" in message
        assert "could not be loaded" in message
        # The originating loader error is preserved, not swallowed.
        assert "ParserError" in message

    def test_schema_violation_is_refused_at_startup(
        self, tmp_path: Path, db_file: Path
    ) -> None:
        """Not just unparseable: a file that parses as YAML but that the
        loader REJECTS (here, an unknown terminal `mode`) fails exactly
        the same way. The gate delegates the verdict to the loader rather
        than re-implementing a weaker check that could disagree with it."""
        (tmp_path / "terminals.yaml").write_text(
            "terminals:\n  - id: t1\n    path: C:/nope/terminal64.exe\n"
            "    mode: definitely_not_a_mode\n",
            encoding="utf-8",
        )

        with pytest.raises(ApiSettingsPathError) as excinfo:
            _make_settings(tmp_path).validate_paths()

        message = str(excinfo.value)
        assert "registry_path" in message
        assert "ValidationError" in message

    def test_a_loadable_registry_is_still_accepted(
        self, tmp_path: Path, db_file: Path
    ) -> None:
        """Non-vacuity guard: the loader check must reject only registries
        the loader itself rejects. A terminal whose declared `path` does
        not exist on this machine is explicitly NOT a load error (it loads
        with `installed=False`), and must not become a startup refusal."""
        (tmp_path / "terminals.yaml").write_text(
            "terminals:\n  - id: darwinex_demo\n"
            "    path: C:/not/installed/here/terminal64.exe\n"
            "    mode: audit_readonly\n",
            encoding="utf-8",
        )

        _make_settings(tmp_path).validate_paths()  # must not raise


class TestListCampaigns:
    """Spec scenario: List and detail endpoints return stored data
    unmodified."""

    def test_returns_stored_campaigns_unmodified(
        self, client: TestClient, db_path: Path
    ) -> None:
        response = client.get("/campaigns")

        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["campaign_id"] == "camp_one"
        assert body[0]["spec"] == {"strategy": "one"}
        assert body[0]["limits"] == _LIMITS

        # No row inserted/updated/deleted as a side effect.
        conn = db.connect(db_path)
        try:
            rows = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()
            assert rows[0] == 1
        finally:
            conn.close()


class TestGetCampaign:
    def test_returns_campaign_detail(self, client: TestClient) -> None:
        response = client.get("/campaigns/camp_one")

        assert response.status_code == 200
        assert response.json()["campaign_id"] == "camp_one"

    def test_unknown_campaign_returns_404(self, client: TestClient) -> None:
        response = client.get("/campaigns/does_not_exist")

        assert response.status_code == 404

    def test_unknown_campaign_404_is_logged_as_warning_with_unchanged_body(
        self, client: TestClient, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Bugfix, `jd-fix-round-1` FIX-A: spec `web-api`, scenario "4xx
        exception is also logged" -- the local `HTTPException` 404 built
        by `not_found_from_key_error()` must ALSO emit an `rtb.api`
        WARNING log record. Response body/status stay exactly the stock
        `{"detail": "..."}` `HTTPException` shape."""
        with caplog.at_level(logging.WARNING, logger="rtb.api"):
            response = client.get("/campaigns/does_not_exist")

        assert response.status_code == 404
        body = response.json()
        assert "does_not_exist" in body["detail"]
        warning_records = [r for r in caplog.records if r.levelname == "WARNING"]
        assert warning_records, "expected a WARNING log record for the local 404 response"
        assert "HTTPException" in warning_records[0].getMessage()


class TestListCampaignCandidates:
    def test_returns_the_campaigns_candidates(self, client: TestClient) -> None:
        response = client.get("/campaigns/camp_one/candidates")

        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["candidate_id"] == "cand_one"
        assert body[0]["params"] == {"period": 14}


class TestGetCandidate:
    def test_returns_candidate_detail_with_no_evidence_yet(self, client: TestClient) -> None:
        response = client.get("/candidates/cand_one")

        assert response.status_code == 200
        body = response.json()
        assert body["candidate_id"] == "cand_one"
        assert body["oos_result"] is None
        assert body["walk_forward_result"] is None
        assert body["sensitivity_result"] is None
        assert body["monte_carlo_result"] is None
        # `phase-8-round2` R2-F1: the fifth evidence block obeys the same
        # absent-means-null convention as the four above it.
        assert body["optimization_result"] is None

    def test_unknown_candidate_returns_404(self, client: TestClient) -> None:
        response = client.get("/candidates/does_not_exist")

        assert response.status_code == 404

    def test_returns_robustness_evidence_when_present(
        self, client: TestClient, db_path: Path
    ) -> None:
        conn = db.connect(db_path)
        try:
            candidate = CandidateRepository(conn).get("cand_one")
            conn.execute(
                "UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate.id,)
            )
            conn.execute(
                "INSERT INTO optimization_results (candidate_id, pass_number, "
                "base_params_json, grid_points_json, grid_metrics_json, scores_json, "
                "objective_name, best_index, best_params_json, best_score, "
                "evaluation_from_utc, evaluation_to_utc, passed, recorded_at_utc) VALUES "
                "(?, 1, '{}', '[]', '[]', '[]', 'net_profit_over_max_drawdown', 0, '{}', "
                "1.0, '2020-01-01', '2020-06-30', 1, '2020-01-01T00:00:00Z')",
                (candidate.id,),
            )
            conn.execute(
                "UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,)
            )
            conn.execute(
                "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
                "metrics_json, recorded_at_utc) VALUES (?, ?, NULL, 1, '{\"net_profit\": 10}', "
                "'2020-01-01T00:00:00Z')",
                (candidate.campaign_id, candidate.id),
            )
            conn.execute(
                "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?",
                (candidate.id,),
            )
            WalkForwardResultRepository(conn).insert(
                candidate_id=candidate.id,
                fold_windows_json="[]",
                fold_metrics_json="[]",
                profitable_fold_fraction=1.0,
                max_fold_profit_share=0.2,
                passed=True,
                recorded_at_utc="2020-01-02T00:00:00Z",
            )
            conn.execute(
                "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?",
                (candidate.id,),
            )
            SensitivityResultRepository(conn).insert(
                candidate_id=candidate.id,
                base_params_json="{}",
                grid_points_json="[]",
                grid_metrics_json="[]",
                robust_point_fraction=1.0,
                baseline_net_profit=10.0,
                evaluation_from_utc="2020-01-01",
                evaluation_to_utc="2020-05-31",
                passed=True,
                recorded_at_utc="2020-01-03T00:00:00Z",
            )
            conn.execute(
                "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?",
                (candidate.id,),
            )
            MonteCarloResultRepository(conn).insert(
                candidate_id=candidate.id,
                passed=True,
                real_max_drawdown=10.0,
                result_json="{}",
                recorded_at_utc="2020-01-04T00:00:00Z",
            )
            conn.commit()
        finally:
            conn.close()

        response = client.get("/candidates/cand_one")

        assert response.status_code == 200
        body = response.json()
        assert body["oos_result"]["metrics"] == {"net_profit": 10}
        assert body["walk_forward_result"]["passed"] is True
        assert body["sensitivity_result"]["passed"] is True
        assert body["monte_carlo_result"]["passed"] is True
        # `phase-8-round2` R2-F1: this test already seeded an
        # `optimization_results` row (the OPTIMIZED gate's structural
        # prerequisite) and then never looked at it -- the whole stage was
        # invisible in the response.
        assert body["optimization_result"]["pass_number"] == 1
        assert body["optimization_result"]["passed"] is True


class TestGetCandidateOptimizationEvidence:
    """`phase-8-round2` R2-F1: `optimization_results` (migration 010) is a
    FIFTH persisted evidence stage that `GET /candidates/{id}` never
    projected, so a human auditing an `APPROVED_FOR_DEMO` candidate could
    see only `optimization_passes`, a bare COUNT. These tests assert
    against REAL rows written through `OptimizationResultRepository`, not
    mocks."""

    @staticmethod
    def _record_pass(
        conn: sqlite3.Connection,
        candidate_id: int,
        *,
        pass_number: int,
        best_score: float,
        passed: bool,
    ) -> None:
        # Migration 010's `optimization_results_insert_requires_
        # backtested_or_optimized_candidate` trigger refuses an insert for
        # a candidate outside those two states, so stage it first exactly
        # as the real gate does.
        conn.execute(
            "UPDATE candidates SET state = ? WHERE id = ?",
            ("OPTIMIZED" if pass_number > 1 else "BACKTESTED", candidate_id),
        )
        OptimizationResultRepository(conn).insert(
            candidate_id=candidate_id,
            pass_number=pass_number,
            base_params_json=json.dumps({"period": 14}),
            grid_points_json=json.dumps([{"period": 14}, {"period": 21}]),
            grid_metrics_json=json.dumps([{"net_profit": 10.0}, {"net_profit": 25.0}]),
            scores_json=json.dumps([0.5, 2.5]),
            objective_name="net_profit_over_max_drawdown",
            best_index=1,
            best_params_json=json.dumps({"period": 21}),
            best_score=best_score,
            evaluation_from_utc="2020-01-01T00:00:00Z",
            evaluation_to_utc="2020-06-30T00:00:00Z",
            passed=passed,
            recorded_at_utc=f"2020-01-0{pass_number}T00:00:00Z",
        )
        if passed:
            conn.execute(
                "UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate_id,)
            )

    def test_returns_the_selected_point_score_and_grid_when_a_pass_passed(
        self, client: TestClient, db_path: Path
    ) -> None:
        conn = db.connect(db_path)
        try:
            candidate = CandidateRepository(conn).get("cand_one")
            self._record_pass(conn, candidate.id, pass_number=1, best_score=2.5, passed=True)
            conn.commit()
        finally:
            conn.close()

        response = client.get("/candidates/cand_one")

        assert response.status_code == 200
        block = response.json()["optimization_result"]
        assert block is not None
        assert block["candidate_id"] == candidate.id
        assert block["pass_number"] == 1
        assert block["objective_name"] == "net_profit_over_max_drawdown"
        assert block["best_index"] == 1
        assert block["best_score"] == 2.5
        assert block["passed"] is True
        assert block["evaluation_from_utc"] == "2020-01-01T00:00:00Z"
        assert block["evaluation_to_utc"] == "2020-06-30T00:00:00Z"
        assert block["recorded_at_utc"] == "2020-01-01T00:00:00Z"
        # Stored JSON blobs are DECODED once, exactly like the other four
        # blocks -- never re-serialized or reshaped.
        assert block["base_params"] == {"period": 14}
        assert block["best_params"] == {"period": 21}
        assert block["grid_points"] == [{"period": 14}, {"period": 21}]
        assert block["grid_metrics"] == [{"net_profit": 10.0}, {"net_profit": 25.0}]
        assert block["scores"] == [0.5, 2.5]

    def test_returns_null_for_a_candidate_that_never_reached_optimized(
        self, client: TestClient
    ) -> None:
        response = client.get("/candidates/cand_one")

        assert response.status_code == 200
        assert response.json()["optimization_result"] is None

    def test_returns_null_when_every_recorded_pass_failed(
        self, client: TestClient, db_path: Path
    ) -> None:
        """A failed pass is persisted evidence but was never gated on, so
        it must not be presented as the candidate's optimization result --
        `optimization_passes` stays the honest count of attempts."""
        conn = db.connect(db_path)
        try:
            candidate = CandidateRepository(conn).get("cand_one")
            self._record_pass(conn, candidate.id, pass_number=1, best_score=0.1, passed=False)
            conn.commit()
        finally:
            conn.close()

        response = client.get("/candidates/cand_one")

        assert response.status_code == 200
        assert response.json()["optimization_result"] is None

    def test_returns_the_latest_passed_pass_for_a_multi_pass_candidate(
        self, client: TestClient, db_path: Path
    ) -> None:
        """`optimization_results` is the only MULTI-PASS evidence table
        (`OPTIMIZED -> OPTIMIZED` self-loop). The block must show the pass
        whose best params the rest of the pipeline actually ran on -- the
        highest-`pass_number` passed row -- not the first one."""
        conn = db.connect(db_path)
        try:
            candidate = CandidateRepository(conn).get("cand_one")
            self._record_pass(conn, candidate.id, pass_number=1, best_score=2.5, passed=True)
            self._record_pass(conn, candidate.id, pass_number=2, best_score=7.5, passed=True)
            conn.commit()
        finally:
            conn.close()

        response = client.get("/candidates/cand_one")

        assert response.status_code == 200
        block = response.json()["optimization_result"]
        assert block["pass_number"] == 2
        assert block["best_score"] == 7.5

    def test_optimization_passes_count_keeps_its_own_meaning(
        self, client: TestClient, db_path: Path
    ) -> None:
        """The new block is ADDITIVE: `optimization_passes` is still the
        candidates-table counter, untouched by this projection."""
        conn = db.connect(db_path)
        try:
            candidate = CandidateRepository(conn).get("cand_one")
            self._record_pass(conn, candidate.id, pass_number=1, best_score=2.5, passed=True)
            conn.execute(
                "UPDATE candidates SET optimization_passes = 3 WHERE id = ?", (candidate.id,)
            )
            conn.commit()
        finally:
            conn.close()

        response = client.get("/candidates/cand_one")

        body = response.json()
        assert body["optimization_passes"] == 3
        assert body["optimization_result"]["pass_number"] == 1


class TestHostHeaderHardening:
    """Spec `web-api`, requirement "Host-Header Restriction to Loopback
    Names": `TrustedHostMiddleware` rejects any non-loopback `Host`
    header before it reaches any route handler; loopback names pass
    through normally."""

    def test_non_loopback_host_is_rejected(self, client: TestClient) -> None:
        response = client.get("/campaigns", headers={"host": "attacker.example.com"})
        assert response.status_code == 400

    def test_loopback_ip_with_port_passes(self, client: TestClient) -> None:
        response = client.get("/campaigns", headers={"host": "127.0.0.1:8000"})
        assert response.status_code == 200

    def test_localhost_passes(self, client: TestClient) -> None:
        response = client.get("/campaigns", headers={"host": "localhost"})
        assert response.status_code == 200


def _flatten_routes(routes) -> list:
    """Recurse into every `app.include_router(...)`-added wrapper so the
    real `APIRoute` leaves are visible (bugfix, `jd-fix-round-1` FIX-6):
    with FastAPI 0.139.2, `app.include_router(...)` leaves opaque
    `fastapi.routing._IncludedRouter` wrapper objects directly in
    `app.routes` -- they have no `.methods`/`.path` of their own, only an
    `.original_router` attribute holding the real `APIRouter` (with its
    own nested `.routes`). The naive `getattr(route, "methods", None)`
    loop this test used to run skipped every one of those wrappers via
    `continue`, silently never seeing ANY of `rtb.api`'s actual routes --
    the "no mutation route" invariant was never actually checked."""
    flattened: list = []
    for route in routes:
        original_router = getattr(route, "original_router", None)
        if original_router is not None:
            flattened.extend(_flatten_routes(original_router.routes))
            continue
        nested_routes = getattr(route, "routes", None)
        if nested_routes is not None:
            flattened.extend(_flatten_routes(nested_routes))
            continue
        flattened.append(route)
    return flattened


# The sanctioned exceptions. Every OTHER route in this app must be
# GET/HEAD/OPTIONS only, and this set is deliberately hard to grow: an
# entry here is a decision, and each one states what it does NOT touch.
#
#   * `POST /audits/run` executes an on-demand READ-ONLY audit against a
#     connected MT5 account and persists its verdict -- it is audit
#     EXECUTION, not a mutation of any research-data record (no
#     campaign/candidate/approved-package/baseline row is ever created,
#     updated, or deleted by it).
#
#   * `POST /campaigns` (change `campaign-config-bound-at-creation`)
#     CREATES a campaign together with its declared write-once robustness
#     config. Added deliberately, not by drift: `CampaignRepository.
#     create()` previously had no production caller at all, so campaigns
#     existed only via out-of-band SQL and their canonical robustness
#     config was always bound as an invisible side effect of whichever
#     candidate drove first.
#
#     Why it does not weaken the invariant this test guards. The spec
#     scenario is "no mutation route exists for BASELINE APPROVAL", and
#     more broadly: no route may ADVANCE a campaign, candidate, baseline
#     or approved package. Creating a campaign advances nothing -- it
#     brings into existence a record whose every subsequent state change
#     still has no HTTP surface whatsoever. It writes exactly two rows
#     (`campaigns`, `campaign_robustness_configs`), touches no existing
#     row, spends no OOS "one look" (`oos_results` stays empty -- see
#     `test_api_campaign_create.py::TestCreateCampaignSuccess::
#     test_creation_writes_no_oos_row_and_leaves_the_lock_untouched`),
#     traverses no state-machine edge, and reaches no MT5 terminal.
#
#   * `POST /campaigns/{id}/bind` atomically writes only the next-start
#     binding file; it cannot change an already-open MCP session.
#   * `POST /candidates/{id}/drive` and `POST /approved-packages/{id}/export`
#     create closed `operator_jobs` records and launch existing composition
#     roots. Neither route edits evidence or accepts arbitrary commands.
#
# Update this set by adding an entry with that same reasoning spelled
# out, never by loosening the assertion below.
_SANCTIONED_MUTATION_ROUTES = frozenset(
    {
        ("/audits/run", "POST"),
        ("/campaigns", "POST"),
        ("/campaigns/{campaign_id}/bind", "POST"),
        ("/candidates/{candidate_id}/drive", "POST"),
        ("/candidates/{candidate_id}/staged-executions", "POST"),
        ("/approved-packages/{approved_package_id}/export", "POST"),
        ("/campaigns/{campaign_id}/research-requests", "POST"),
        ("/research-requests/{request_id}/advance", "POST"),
    }
)
_SANCTIONED_READ_ONLY_POST_ROUTES = frozenset({("/execution-profiles/compatibility", "POST")})

# No route in this app may ever expose an in-place-change or removal verb
# (change `campaign-config-bound-at-creation`). Stated as its own rule
# rather than folded into the set above, because the sanctioned POSTs
# create records/actions or next-start configuration; none implies that a
# PUT/PATCH/DELETE could ever be justified: every research record this app
# serves is write-once or state-machine-governed, so an edit/removal verb
# has no honest meaning here regardless of which resource it targeted.
_FORBIDDEN_MUTATION_METHODS = frozenset({"PUT", "PATCH", "DELETE"})


class TestNoMutationRouteExists:
    """Spec scenario: No mutation route exists for baseline approval."""

    def test_no_route_maps_to_a_mutation_verb(self, client: TestClient) -> None:
        app = client.app
        flattened = _flatten_routes(app.routes)
        api_routes = [route for route in flattened if getattr(route, "methods", None) is not None]

        # Non-vacuous-pass proof (bugfix, FIX-6): the flattened set must
        # actually contain real routes, including the one sanctioned
        # mutation route -- otherwise this assertion set would trivially
        # pass over an empty/wrong set exactly like the pre-fix bug did.
        assert api_routes, (
            "flattened route set must be non-empty to prove this check is not vacuous"
        )
        seen_paths = {getattr(route, "path", None) for route in api_routes}
        assert "/audits/run" in seen_paths, (
            "expected the flattened route set to include the sanctioned "
            "POST /audits/run route -- this test cannot prove anything "
            "about mutation routes if it can't even see them"
        )
        # Judgment Day SUGGESTION item (change `campaign-config-bound-at-
        # creation`): this non-vacuous-pass proof was never updated when
        # `POST /campaigns` joined `_SANCTIONED_MUTATION_ROUTES` above, so
        # a silent drop of that route's registration would have left this
        # test passing over a route set that could no longer see it.
        assert "/campaigns" in seen_paths, (
            "expected the flattened route set to include the sanctioned "
            "POST /campaigns route -- this test cannot prove anything "
            "about mutation routes if it can't even see them"
        )
        assert "/execution-profiles/compatibility" in seen_paths

        for route in api_routes:
            path = getattr(route, "path", route)
            mutation_methods = route.methods - {"GET", "HEAD", "OPTIONS"}
            for method in mutation_methods:
                assert (path, method) in (
                    _SANCTIONED_MUTATION_ROUTES | _SANCTIONED_READ_ONLY_POST_ROUTES
                ), (
                    f"route {path!r} exposes unsanctioned mutation method {method!r}"
                )

    def test_no_route_exposes_an_edit_or_removal_verb(self, client: TestClient) -> None:
        """Independent of the sanctioned-route set above: PUT/PATCH/DELETE
        are refused for EVERY path, so growing that set can never
        accidentally admit one -- see `_FORBIDDEN_MUTATION_METHODS`."""
        api_routes = [
            route
            for route in _flatten_routes(client.app.routes)
            if getattr(route, "methods", None) is not None
        ]
        assert api_routes, (
            "flattened route set must be non-empty to prove this check is not vacuous"
        )

        offending = [
            (getattr(route, "path", route), method)
            for route in api_routes
            for method in route.methods & _FORBIDDEN_MUTATION_METHODS
        ]
        assert not offending, f"routes expose edit/removal verbs: {offending!r}"


class TestEmptyDatabaseListEndpoints:
    """FIX-8 (bugfix, `jd-fix-round-1`): every list endpoint returns 200
    `[]` for a genuinely EMPTY database (no seed data at all) -- unlike
    this module's own `client`/`db_path` fixtures, which always seed one
    campaign/candidate."""

    @pytest.fixture
    def empty_client(self, tmp_path: Path) -> TestClient:
        empty_db_path = tmp_path / "empty.db"
        conn = db.connect(empty_db_path)
        conn.close()
        settings = ApiSettings(
            db_path=empty_db_path, registry_path=tmp_path / "terminals.yaml"
        )
        return TestClient(create_app(settings), base_url="http://127.0.0.1")

    def test_empty_campaigns_returns_200_empty_list(self, empty_client: TestClient) -> None:
        response = empty_client.get("/campaigns")
        assert response.status_code == 200
        assert response.json() == []

    def test_empty_approved_packages_returns_200_empty_list(
        self, empty_client: TestClient
    ) -> None:
        response = empty_client.get("/approved-packages")
        assert response.status_code == 200
        assert response.json() == []

    def test_empty_audit_results_returns_200_empty_list(self, empty_client: TestClient) -> None:
        response = empty_client.get("/audit-results")
        assert response.status_code == 200
        assert response.json() == []


class TestApprovedPackagesAndAuditResultsEndpoints:
    """FIX-8 -- HTTP-level payload-shape coverage for
    `GET /approved-packages` and `GET /audit-results`, neither of which
    had any test in this module before this fix. Also covers FIX-5's
    unknown-package-id-404 / real-package-zero-audits-200[] scenarios."""

    def test_list_approved_packages_returns_stored_shape(
        self, client: TestClient, db_path: Path
    ) -> None:
        conn = db.connect(db_path)
        try:
            package = _setup_approved_package(conn, suffix="pkg_shape")
        finally:
            conn.close()

        response = client.get("/approved-packages")

        assert response.status_code == 200
        body = response.json()
        matching = [entry for entry in body if entry["id"] == package.id]
        assert len(matching) == 1
        entry = matching[0]
        assert entry["candidate_id"] == package.candidate_id
        assert entry["code_sha256"] == package.code_sha256
        assert entry["package_sha256"] == package.package_sha256
        assert isinstance(entry["manifest"], dict)

    def test_list_audits_for_unknown_package_returns_404(self, client: TestClient) -> None:
        """FIX-5: unlike `GET /campaigns/{id}/candidates`'s existing
        404-on-unknown-id behavior, this endpoint previously returned
        200 `[]` for ANY id, indistinguishable from a real package with
        zero audits."""
        response = client.get("/approved-packages/999999/audits")
        assert response.status_code == 404

    def test_list_audits_for_real_package_with_zero_audits_returns_200_empty_list(
        self, client: TestClient, db_path: Path
    ) -> None:
        """FIX-5: a REAL package id with no recorded audits yet must
        still be 200 `[]` -- the 404 above is only for a genuinely
        unknown id, never a real one with no evidence yet."""
        conn = db.connect(db_path)
        try:
            package = _setup_approved_package(conn, suffix="pkg_no_audits")
        finally:
            conn.close()

        response = client.get(f"/approved-packages/{package.id}/audits")

        assert response.status_code == 200
        assert response.json() == []

    def test_list_audit_results_returns_stored_shape(
        self, client: TestClient, db_path: Path
    ) -> None:
        conn = db.connect(db_path)
        try:
            package = _setup_approved_package(conn, suffix="pkg_audit_shape")
            result = AuditResultRepository(conn).record(
                approved_package_id=package.id,
                audit_hash="shape_hash",
                deals_sha256="shape_deals",
                terminal_id="darwinex_demo",
                account_login=1,
                account_kind="demo",
                window_start_utc="2020-01-01T00:00:00Z",
                window_end_utc="2020-01-02T00:00:00Z",
                verdict="PASS",
                blocked_reason=None,
                comparison_json="{}",
                threshold_config_json="{}",
                deal_count=1,
                recorded_at_utc="2020-01-05T00:00:00Z",
            )
            conn.commit()
        finally:
            conn.close()

        response = client.get("/audit-results")

        assert response.status_code == 200
        body = response.json()
        matching = [entry for entry in body if entry["id"] == result.id]
        assert len(matching) == 1
        entry = matching[0]
        assert entry["verdict"] == "PASS"
        assert entry["approved_package_id"] == package.id
        assert entry["terminal_id"] == "darwinex_demo"
        assert entry["deal_count"] == 1
