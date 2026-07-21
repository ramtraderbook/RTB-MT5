"""Tests for the audit-execution endpoint and `python -m rtb.api`
entrypoint (change `phase-8a-web-api`, PR2, spec `web-api`).

Uses `ApiSettings(mt5_api_factory=lambda: fake_mt5)` (design's "DI of
infra" decision) so every scenario runs without a real, running MT5
terminal, over a TMP-FILE SQLite database (never `:memory:`, matching
`test_api_read.py`'s per-request connection lifecycle)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from rtb.api import __main__ as api_main
from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.storage import db
from rtb.storage.audits import AuditResultRepository
from tests.conftest import FakeMT5
from tests.test_audit_runner import _iso, _setup_approved_package, _sound_fake_mt5

_WINDOW_START = _iso(1_700_000_050.0)
_WINDOW_END = _iso(1_700_000_300.0)


def _write_registry(path: Path, *, audit_terminal_path: Path, research_terminal_path: Path) -> None:
    audit_terminal_path.touch()  # exists on disk -> loader derives installed=True
    payload = {
        "terminals": [
            {"id": "darwinex_demo", "path": str(audit_terminal_path), "mode": "audit_readonly"},
            {"id": "research_one", "path": str(research_terminal_path), "mode": "research"},
        ]
    }
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")


@pytest.fixture
def registry_path(tmp_path: Path) -> Path:
    path = tmp_path / "terminals.yaml"
    _write_registry(
        path,
        audit_terminal_path=tmp_path / "terminal64.exe",
        research_terminal_path=tmp_path / "research_terminal64.exe",
    )
    return path


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "rtb.db"


def _seed_package(db_path: Path, *, suffix: str, with_baseline: bool = True):
    conn = db.connect(db_path)
    try:
        _, candidate, package = _setup_approved_package(
            conn, suffix=suffix, with_baseline=with_baseline
        )
    finally:
        conn.close()
    return candidate, package


def _client(db_path: Path, registry_path: Path, fake_mt5: FakeMT5) -> TestClient:
    settings = ApiSettings(
        db_path=db_path, registry_path=registry_path, mt5_api_factory=lambda: fake_mt5
    )
    return TestClient(create_app(settings))


def _run_request(candidate_id: int, terminal_id: str = "darwinex_demo") -> dict[str, object]:
    return {
        "terminal_id": terminal_id,
        "candidate_id": candidate_id,
        "window_start_utc": _WINDOW_START,
        "window_end_utc": _WINDOW_END,
    }


class TestNonAuditReadonlyTerminalRejected:
    """Spec scenario: research terminal rejected before connecting."""

    def test_research_terminal_returns_4xx_and_never_connects(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix="research_reject")
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post(
            "/audits/run", json=_run_request(candidate.id, terminal_id="research_one")
        )

        assert 400 <= response.status_code < 500
        assert fake_mt5.initialize_calls == []


class TestUnknownTerminalRejected:
    """Spec scenario: unknown terminal id rejected before connecting."""

    def test_unknown_terminal_returns_4xx_and_never_connects(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix="unknown_terminal")
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post(
            "/audits/run", json=_run_request(candidate.id, terminal_id="does_not_exist")
        )

        assert 400 <= response.status_code < 500
        assert fake_mt5.initialize_calls == []


class TestMissingRequiredInput:
    """Spec scenario: Missing required input yields a 4xx response."""

    @pytest.mark.parametrize(
        "missing_field", ["terminal_id", "candidate_id", "window_start_utc", "window_end_utc"]
    )
    def test_missing_field_returns_422_before_connecting(
        self, db_path: Path, registry_path: Path, missing_field: str
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix=f"missing_{missing_field}")
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)
        body = _run_request(candidate.id)
        del body[missing_field]

        response = client.post("/audits/run", json=body)

        assert response.status_code == 422
        assert fake_mt5.initialize_calls == []
        conn = db.connect(db_path)
        try:
            assert AuditResultRepository(conn).list_audit_results() == ()
        finally:
            conn.close()


class TestConnectionFailureYieldsHttpError:
    """Spec scenario: Connection failure yields an HTTP error and no
    persisted row."""

    def test_terminal_connect_failed_returns_503_no_row_inserted(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix="connect_failed")
        fake_mt5 = FakeMT5(initialize_result=False)
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post("/audits/run", json=_run_request(candidate.id))

        assert response.status_code == 503
        conn = db.connect(db_path)
        try:
            assert AuditResultRepository(conn).list_audit_results() == ()
        finally:
            conn.close()


class TestBlockedVerdictIsSuccessful:
    """Spec scenarios: "A persisted BLOCKED verdict is a successful
    response" and "Successful PASS/FAIL/BLOCKED audit always returns
    200" -- BLOCKED is data, not an HTTP error."""

    def test_no_active_baseline_yields_200_with_blocked_verdict(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, package = _seed_package(db_path, suffix="blocked", with_baseline=False)
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post("/audits/run", json=_run_request(candidate.id))

        assert response.status_code == 200
        body = response.json()
        assert body["verdict"] == "BLOCKED"
        assert body["approved_package_id"] == package.id
        assert fake_mt5.shutdown_called is True


class TestConnectionAlwaysReleased:
    """Spec scenario: Connection is released even when run_audit raises
    -- `disconnect()` runs in `finally` on both success and error paths
    (once `connect()` itself has succeeded)."""

    def test_shutdown_called_after_a_successful_run(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix="shutdown_success", with_baseline=False)
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post("/audits/run", json=_run_request(candidate.id))

        assert response.status_code == 200
        assert fake_mt5.shutdown_called is True

    def test_shutdown_called_after_run_audit_raises(
        self, db_path: Path, registry_path: Path
    ) -> None:
        # No approved_packages row for this candidate_id at all --
        # run_audit() raises ApprovedPackageNotFoundError AFTER connect()
        # has already succeeded.
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post("/audits/run", json=_run_request(999_999))

        assert response.status_code == 404
        assert fake_mt5.shutdown_called is True
        conn = db.connect(db_path)
        try:
            assert AuditResultRepository(conn).list_audit_results() == ()
        finally:
            conn.close()


class TestEntrypointLoopbackOnly:
    """Task 6.2: `python -m rtb.api` binds loopback only, with no
    `--host` flag -- host is a hardcoded module constant."""

    def test_loopback_host_constant(self) -> None:
        assert api_main._LOOPBACK_HOST == "127.0.0.1"

    def test_no_host_flag_exists(self) -> None:
        with pytest.raises(SystemExit):
            api_main._parse_args(["--db", "x", "--registry", "y", "--host", "0.0.0.0"])
