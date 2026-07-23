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
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings, ApiSettingsPathError
from rtb.storage import db
from rtb.storage.audits import AuditResultRepository
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    SensitivityResultRepository,
    WalkForwardResultRepository,
)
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
        that does not exist at all is an operator error."""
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


# The ONE sanctioned exception: `POST /audits/run` executes an on-demand
# READ-ONLY audit against a connected MT5 account and persists its
# verdict -- it is audit EXECUTION, not a mutation of any research-data
# record (no campaign/candidate/approved-package/baseline row is ever
# created, updated, or deleted by it). Every other route in this app
# must be GET/HEAD/OPTIONS only.
_SANCTIONED_MUTATION_ROUTES = frozenset({("/audits/run", "POST")})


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

        for route in api_routes:
            path = getattr(route, "path", route)
            mutation_methods = route.methods - {"GET", "HEAD", "OPTIONS"}
            for method in mutation_methods:
                assert (path, method) in _SANCTIONED_MUTATION_ROUTES, (
                    f"route {path!r} exposes unsanctioned mutation method {method!r}"
                )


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
