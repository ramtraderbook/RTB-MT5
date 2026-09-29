"""Acceptance coverage for the read-only strategy-library API (feature
`reusable-strategy-library`, work unit T3).

What this file pins:

- the three GET projections answer over a REAL published library on a temporary
  database, and they report INCOMPLETE evidence as incomplete -- a version whose
  smoke evidence was never observed is `qualified: false` with `smoke: missing`,
  never a green badge and never a silence;
- a strategy that exists only as a pending registration is listed with `null`
  name/description, so the UI can show the gap instead of a guessed name;
- the compatibility preview returns the three-valued verdict verbatim, with
  `executable` false whenever the status is not `compatible` and whenever the
  version is not technically qualified;
- the preview is a GET and creates nothing: no campaign, request, candidate,
  job or library row, and no file in the managed artifact root, before or after
  even an `incompatible` preview;
- a traversal-shaped identifier, a malformed inputs document, a malformed digest
  and an undefined direction are refused without a 500 and without touching the
  filesystem: no request can name a path at all;
- every response is a projection: no EX5 and no compiled artifact is ever
  exposed.

The published state is built by the SERVICE-level fixtures in
`tests/test_strategy_library_preview.py` (the same real writers: campaign,
registered design, `StrategyLibrary.publish_version()` and the append-only
evidence repository), so this file adds no second way to fabricate a library.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from tests.test_strategy_library_preview import (
    _CAMPAIGN_ID,
    _DESIGN_ID,
    _PROFILE_WINDOWS,
    _build_env,
    _Env,
    _store_profile,
)

_STRATEGY_ID = f"strategy-{_DESIGN_ID}"


def _settings(env: _Env, generation_root: Path) -> ApiSettings:
    """Settings whose derived library root IS the fixture's artifact root.

    The API resolves the managed artifact root from its own configured
    generation root through `default_library_artifact_root()`, so the fixture
    publishes where the API will look -- which is also what proves the
    derivation: `source_integrity` could not be `compatible` otherwise.
    """
    return ApiSettings(
        db_path=env.tmp_path / "research.db",
        registry_path=env.tmp_path / "terminals.yaml",
        generation_root=generation_root,
    )


@pytest.fixture
def published(tmp_path: Path) -> tuple[_Env, TestClient]:
    generation_root = tmp_path / "var" / "generation"
    env = _build_env(
        tmp_path,
        checks={"compile": "passed", "static": "passed"},
        artifact_root=generation_root.parent / "strategy-library",
    )
    client = TestClient(create_app(_settings(env, generation_root)), base_url="http://127.0.0.1")
    return env, client


def _version_detail(env: _Env, client: TestClient) -> dict[str, object]:
    response = client.get(f"/strategy-library/{_STRATEGY_ID}/versions/{env.version_id}")
    assert response.status_code == 200, response.text
    return response.json()


def _preview_query(env: _Env, client: TestClient, **overrides: object) -> str:
    manifest = _version_detail(env, client)["version"]["manifest_sha256"]
    assert env.profile_id is not None
    params: dict[str, object] = {
        "expected_manifest_sha256": manifest,
        "symbol": "EURUSD",
        "timeframe": "H1",
        "profile_id": env.profile_id,
        "inputs_json": json.dumps({"FastPeriod": 10}),
        # The proposed evaluation's required window SET, which is the input the
        # profile admission authority consumes -- a request without it is a
        # request that describes no evaluation.
        "evaluation_windows_json": json.dumps([list(window) for window in _PROFILE_WINDOWS]),
    }
    params.update(overrides)
    return urlencode({key: value for key, value in params.items() if value is not None})


def _preview(
    env: _Env, client: TestClient, **overrides: object
) -> dict[str, object]:
    response = client.get(
        f"/strategy-library/{_STRATEGY_ID}/versions/{env.version_id}/reuse-preview"
        f"?{_preview_query(env, client, **overrides)}"
    )
    assert response.status_code == 200, response.text
    return response.json()


# --- the catalog and the dossier -----------------------------------------


class TestTheCatalogIsHonest:
    def test_incomplete_evidence_is_reported_as_incomplete(
        self, published: tuple[_Env, TestClient]
    ) -> None:
        env, client = published

        response = client.get("/strategy-library")

        assert response.status_code == 200, response.text
        (strategy,) = response.json()
        assert strategy["library_strategy_id"] == _STRATEGY_ID
        assert strategy["name"] == "Turtle Donchian H1 Long"
        (version,) = strategy["versions"]
        assert version["version_id"] == env.version_id
        assert version["qualified"] is False
        assert version["eligible_for_compatibility_execution"] is False
        assert version["checks"] == {
            "compile": "passed",
            "static": "passed",
            "smoke": "missing",
            "semantic": "missing",
        }
        assert version["subject_symbol"] == "EURUSD"
        assert version["subject_timeframe"] == "H1"
        assert [item["name"] for item in version["supported_inputs"]] == [
            "FastPeriod",
            "InpFixedLot",
            "InpRiskPerTrade",
        ]
        # No EX5, no compiled artifact and no absolute path anywhere.
        flattened = json.dumps(response.json())
        assert ".ex5" not in flattened
        assert "C:" not in flattened

    def test_a_pending_registration_is_listed_without_a_guessed_name(
        self, tmp_path: Path
    ) -> None:
        generation_root = tmp_path / "var" / "generation"
        env = _build_env(tmp_path, publish=False)
        from rtb.storage.strategy_library import StrategyLibraryPublicationRepository

        StrategyLibraryPublicationRepository(env.conn).register_pending_registration(
            pending_id="pending-api-0001",
            library_strategy_id=_STRATEGY_ID,
            design_id=_DESIGN_ID,
            campaign_id=_CAMPAIGN_ID,
            candidate_id="20260923-preview-cand-001",
            provenance_sha256="b" * 64,
            authored_source_sha256="a" * 64,
            missing_metadata=("name", "strategy_description"),
            reason="user-confirmed publication metadata is incomplete: name, strategy_description",
            created_at_utc="2026-09-24T00:00:00Z",
        )
        env.conn.commit()
        client = TestClient(
            create_app(_settings(env, generation_root)), base_url="http://127.0.0.1"
        )

        (strategy,) = client.get("/strategy-library").json()

        assert strategy["name"] is None
        assert strategy["description"] is None
        assert strategy["created_at_utc"] is None
        assert strategy["versions"] == []
        (pending,) = strategy["pending_registrations"]
        assert pending["missing_metadata"] == ["name", "strategy_description"]
        assert pending["resolved_version_id"] is None

    def test_the_dossier_returns_the_contract_dependencies_and_evidence(
        self, published: tuple[_Env, TestClient]
    ) -> None:
        env, client = published

        detail = _version_detail(env, client)

        assert detail["version"]["version_id"] == env.version_id
        assert detail["version"]["dependencies"]["kernel_version"]
        assert {item["path"] for item in detail["version"]["dependencies"]["dependencies"]} == {
            f"Include/RTB/{path.name}"
            for path in sorted((env.kernel_root).iterdir())
            if path.is_file()
        }
        assert {item["check_kind"] for item in detail["evidence"]} == {
            "compile",
            "static",
            "smoke",
            "semantic",
        }
        assert detail["evaluation_links"] == []
        assert detail["strategy"]["library_strategy_id"] == _STRATEGY_ID

    def test_an_unknown_version_or_strategy_is_404(
        self, published: tuple[_Env, TestClient]
    ) -> None:
        env, client = published

        assert client.get(f"/strategy-library/{_STRATEGY_ID}/versions/v-nope").status_code == 404
        assert (
            client.get(f"/strategy-library/strategy-other/versions/{env.version_id}").status_code
            == 404
        )

    def test_the_library_paths_expose_only_get(self, published: tuple[_Env, TestClient]) -> None:
        _, client = published

        paths = client.get("/openapi.json").json()["paths"]

        library_paths = {
            path: sorted(methods)
            for path, methods in paths.items()
            if path.startswith("/strategy-library")
        }
        assert library_paths
        assert {
            "/strategy-library": ["get"],
            "/strategy-library/{library_strategy_id}/versions/{version_id}": ["get"],
            "/strategy-library/{library_strategy_id}/versions/{version_id}/reuse-preview": [
                "get"
            ],
        } == library_paths


# --- the preview --------------------------------------------------------


class TestThePreviewVerdicts:
    def test_a_compatible_contract_is_still_not_executable_while_smoke_is_unobserved(
        self, published: tuple[_Env, TestClient]
    ) -> None:
        preview = _preview(published[0], published[1])

        assert preview["status"] == "compatible"
        assert preview["qualified"] is False
        assert preview["executable"] is False
        assert any(
            blocker.startswith("technical_qualification") for blocker in preview["blockers"]
        )
        assert [item["name"] for item in preview["criteria"]] == [
            "selection",
            "source_integrity",
            "kernel_dependencies",
            "supported_inputs",
            "timeframe",
            "direction",
            "profile",
            "capital",
            "risk_currency",
            "volume_prerequisites",
        ]
        assert preview["technical_qualification"]["checks"]["smoke"]["state"] == "missing"

    def test_an_unpinned_selection_is_unknown_and_never_executable(
        self, published: tuple[_Env, TestClient]
    ) -> None:
        preview = _preview(published[0], published[1], expected_manifest_sha256=None)

        assert preview["status"] == "unknown"
        assert preview["executable"] is False
        assert preview["blocked_reason"] is not None

    def test_a_selection_naming_other_content_is_incompatible(
        self, published: tuple[_Env, TestClient]
    ) -> None:
        preview = _preview(published[0], published[1], expected_manifest_sha256="d" * 64)

        assert preview["status"] == "incompatible"
        assert preview["executable"] is False
        assert preview["blocked_reason"].startswith("selection: incompatible")

    def test_a_declared_direction_cannot_be_established(self, tmp_path: Path) -> None:
        """The HISTORICAL undeclared chain, constructed explicitly.

        The shared `published` fixture now publishes a version whose design and
        whose own evidence both state LONG (T4b), so a request naming a
        direction is measured against a STORED declaration. This test is about
        the other fact -- a version that declares nothing establishes nothing --
        and it therefore asks for that chain by name: the design row is drafted
        through the sanctioned repository write (`_admit_or_draft_design()`)
        rather than registered, exactly as a database holding a pre-T4a design
        does, because admission since T4a refuses an undeclared design.
        """
        generation_root = tmp_path / "var" / "generation"
        env = _build_env(
            tmp_path,
            checks={"compile": "passed", "static": "passed"},
            declared_directions=None,
            artifact_root=generation_root.parent / "strategy-library",
        )
        client = TestClient(
            create_app(_settings(env, generation_root)), base_url="http://127.0.0.1"
        )

        preview = _preview(env, client, direction="LONG")

        assert preview["status"] == "unknown"
        assert preview["executable"] is False
        criterion = next(
            item for item in preview["criteria"] if item["name"] == "direction"
        )
        assert criterion["status"] == "unknown"
        assert "no stored authority" in criterion["reason"]
        assert criterion["evidence"]["authority"]["declared_directions"] is None

    def test_a_profile_for_another_symbol_is_incompatible(self, published) -> None:
        env, client = published

        preview = _preview(env, client, symbol="AUDCAD")

        assert preview["status"] == "incompatible"
        criterion = next(item for item in preview["criteria"] if item["name"] == "profile")
        assert criterion["status"] == "incompatible"

    def test_a_selected_profile_is_required_for_the_account_criteria(self, published) -> None:
        env, client = published

        preview = _preview(env, client, profile_id=None)

        assert preview["status"] == "unknown"
        assert {
            item["name"]: item["status"] for item in preview["criteria"]
        }["risk_currency"] == "unknown"

    def test_a_currency_that_is_not_the_authored_one_is_incompatible(
        self, tmp_path: Path
    ) -> None:
        generation_root = tmp_path / "var" / "generation"
        env = _build_env(
            tmp_path,
            checks={"compile": "passed", "static": "passed"},
            artifact_root=generation_root.parent / "strategy-library",
        )
        selected_id, _ = _store_profile(env.conn, currency="EUR")
        env.conn.commit()
        client = TestClient(
            create_app(_settings(env, generation_root)), base_url="http://127.0.0.1"
        )

        preview = _preview(env, client, profile_id=selected_id)

        assert preview["status"] == "incompatible"
        criterion = next(
            item for item in preview["criteria"] if item["name"] == "risk_currency"
        )
        assert criterion["evidence"]["authored_currency"] == "USD"
        assert criterion["evidence"]["requested_currency"] == "EUR"


class TestThePreviewRefusesWithoutLeaking:
    @pytest.mark.parametrize(
        "query",
        [
            "inputs_json=[]",
            "inputs_json={not-json",
            "expected_manifest_sha256=not-a-digest",
            "direction=BOTH",
            "evaluation_windows_json=[]",
            "evaluation_windows_json={not-json",
            "evaluation_windows_json=%5B%22a%22%5D",
            "evaluation_windows_json=%5B%5B%222020-01-01T00%3A00%3A00Z%22%5D%5D",
            "evaluation_windows_json=%5B%5B%222020-01-01T00%3A00%3A00Z%22%2C%222019-01-01T00%3A00%3A00Z%22%5D%5D",
            "requested_capital=not-a-number",
        ],
    )
    def test_a_malformed_request_is_422_before_any_lookup(
        self, published: tuple[_Env, TestClient], query: str
    ) -> None:
        env, client = published

        response = client.get(
            f"/strategy-library/{_STRATEGY_ID}/versions/{env.version_id}/reuse-preview"
            f"?{query}"
        )

        assert response.status_code == 422, response.text
        assert "detail" in response.json()

    @pytest.mark.parametrize(
        ("path", "expected"),
        [
            # A separator inside a path segment is normalized away by the HTTP
            # layer before routing, so no library handler ever runs.
            ("/strategy-library/..%2F..%2Fetc/versions/v-1", 404),
            ("/strategy-library/strategy-ok/versions/..%2F..%2Fresearch.db", 404),
            (
                "/strategy-library/strategy-ok/versions/..%2F..%2Fresearch.db/reuse-preview",
                404,
            ),
            # A BACKSLASH is not a path separator as far as URL routing is
            # concerned, so this one DOES reach the handler -- and is refused by
            # the identifier contract, before any lookup runs. Same for
            # whitespace: a library identity has no legitimate whitespace.
            ("/strategy-library/strategy-ok/versions/..%5C..%5Cresearch.db", 422),
            ("/strategy-library/a%20b/versions/v-1", 422),
            ("/strategy-library/strategy-ok/versions/a%20b", 422),
            ("/strategy-library/strategy-ok/versions/a%20b/reuse-preview", 422),
        ],
    )
    def test_a_traversal_shaped_identifier_is_refused_without_a_500(
        self, published: tuple[_Env, TestClient], path: str, expected: int
    ) -> None:
        env, client = published

        response = client.get(path)

        assert response.status_code == expected, response.text
        body = response.json()
        # A refusal, never a disclosure: no traceback, no database content and
        # no other strategy's version in the body.
        assert set(body) == {"detail"}
        assert "Traceback" not in json.dumps(body)
        assert "SQLite" not in json.dumps(body)
        assert env.version_id not in json.dumps(body)


class TestThePreviewChangesNothing:
    _TABLES = (
        "strategy_library_strategies",
        "strategy_library_versions",
        "strategy_library_evaluation_links",
        "strategy_library_registration_pending",
        "strategy_library_technical_evidence",
        "strategy_library_native_semantic_attestations",
        "campaigns",
        "candidates",
        "strategy_designs",
        "operator_jobs",
        "research_requests",
        "unattended_missions",
        "tester_execution_profiles",
        "campaign_execution_profiles",
    )

    def _snapshot(self, env: _Env) -> tuple[dict[str, int], list[str]]:
        counts = {
            table: env.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in self._TABLES
        }
        files = sorted(str(path) for path in env.artifact_root.rglob("*") if path.is_file())
        return counts, files

    def test_no_row_and_no_artifact_changes_after_every_preview_verdict(
        self, published: tuple[_Env, TestClient]
    ) -> None:
        env, client = published
        before = self._snapshot(env)

        self._preview_all(env, client)

        assert self._snapshot(env) == before
        # The API also serves the library's own catalog and dossier read-only.
        client.get("/strategy-library")
        client.get(f"/strategy-library/{_STRATEGY_ID}/versions/{env.version_id}")
        assert self._snapshot(env) == before

    def _preview_all(self, env: _Env, client: TestClient) -> None:
        for overrides in (
            {},
            {"expected_manifest_sha256": None},
            {"expected_manifest_sha256": "d" * 64},
            {"direction": "LONG"},
            {"symbol": "AUDCAD"},
            {"profile_id": None},
        ):
            response = client.get(
                f"/strategy-library/{_STRATEGY_ID}/versions/{env.version_id}/reuse-preview"
                f"?{_preview_query(env, client, **overrides)}"
            )
            assert response.status_code == 200, response.text

    def test_the_preview_creates_no_campaign_and_no_job(
        self, published: tuple[_Env, TestClient]
    ) -> None:
        env, client = published
        campaigns_before = env.conn.execute("SELECT count(*) FROM campaigns").fetchone()[0]
        jobs_before = env.conn.execute("SELECT count(*) FROM operator_jobs").fetchone()[0]

        self._preview_all(env, client)

        assert env.conn.execute("SELECT count(*) FROM campaigns").fetchone()[0] == (
            campaigns_before
        )
        assert env.conn.execute("SELECT count(*) FROM operator_jobs").fetchone()[0] == (
            jobs_before
        )
        assert env.conn.execute("SELECT count(*) FROM strategy_designs").fetchone()[0] == 1


class TestTheDerivedArtifactRootIsTheOneTheSessionUses:
    def test_the_api_verifies_source_integrity_from_its_own_settings(
        self, published: tuple[_Env, TestClient]
    ) -> None:
        # If the API derived a different root, this criterion would be
        # `unknown` (root absent) or `incompatible` (blob absent) rather than
        # `compatible`, so this assertion pins the derivation end to end.
        preview = _preview(published[0], published[1])

        criterion = next(
            item for item in preview["criteria"] if item["name"] == "source_integrity"
        )
        assert criterion["status"] == "compatible"


class TestThePreviewNeedsADeclaredEvaluation:
    """A proposed evaluation is a MARKET over a WINDOW SET.

    Both are inputs to the profile admission authority, which SKIPS whichever
    scope arguments are unset. A projection that reported agreement without them
    would be reporting a comparison that never ran -- and, on a qualified
    version, would read `executable: true` for an evaluation nobody described.
    """

    @pytest.mark.parametrize(
        "omitted",
        ["evaluation_windows_json", "symbol", "timeframe"],
    )
    def test_an_undeclared_scope_is_unknown_and_never_executable(
        self, published: tuple[_Env, TestClient], omitted: str
    ) -> None:
        env, client = published

        preview = _preview(env, client, **{omitted: None})

        criterion = next(item for item in preview["criteria"] if item["name"] == "profile")
        assert criterion["status"] == "unknown", omitted
        assert "was not declared" in criterion["reason"]
        assert preview["status"] == "unknown"
        assert preview["executable"] is False
        assert preview["blocked_reason"] is not None

    def test_a_window_set_the_profile_does_not_cover_is_incompatible(
        self, published: tuple[_Env, TestClient]
    ) -> None:
        env, client = published

        preview = _preview(
            env,
            client,
            evaluation_windows_json=json.dumps([list(window) for window in _PROFILE_WINDOWS[:2]]),
        )

        criterion = next(item for item in preview["criteria"] if item["name"] == "profile")
        assert criterion["status"] == "incompatible"
        assert "windows differ" in criterion["reason"]
        assert preview["executable"] is False


class TestThePreviewValidatesTheRequestedLotAgainstTheBrokerGrid:
    def test_a_lot_off_the_volume_step_is_refused_rather_than_rounded(
        self, published: tuple[_Env, TestClient]
    ) -> None:
        env, client = published

        preview = _preview(
            env, client, inputs_json=json.dumps({"FastPeriod": 10, "InpFixedLot": 0.015})
        )

        criterion = next(
            item for item in preview["criteria"] if item["name"] == "volume_prerequisites"
        )
        assert criterion["status"] == "incompatible"
        assert "not on this symbol contract's volume grid" in criterion["reason"]
        assert preview["status"] == "incompatible"
        assert preview["executable"] is False

    def test_a_lot_on_the_volume_step_is_accepted(self, published: tuple[_Env, TestClient]) -> None:
        env, client = published

        preview = _preview(
            env, client, inputs_json=json.dumps({"FastPeriod": 10, "InpFixedLot": 0.03})
        )

        criterion = next(
            item for item in preview["criteria"] if item["name"] == "volume_prerequisites"
        )
        assert criterion["status"] == "compatible"
        assert criterion["evidence"]["profile_volume"]["step"] == 0.01


class TestTheProjectionsReadTheDatabaseWithoutMigratingOrCreatingIt:
    """These GETs open ``mode=ro`` with ``query_only``, never ``connect()``.

    `rtb.api.deps.get_conn` MIGRATES on the way in and CREATES a missing file,
    which is right for the routes that own the schema and wrong for three
    projections whose contract is "read what is already published". The file
    identity below is the observable proof: the database this API was pointed at
    is byte-for-byte the same one after every library route ran.
    """

    def _identity(self, path: Path) -> dict[str, object]:
        stat = path.stat()
        return {
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "size": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
            "inode": stat.st_ino,
        }

    def test_an_older_schema_is_refused_and_the_file_is_untouched(self, tmp_path: Path) -> None:
        generation_root = tmp_path / "var" / "generation"
        env = _build_env(
            tmp_path,
            checks={"compile": "passed", "static": "passed"},
            artifact_root=generation_root.parent / "strategy-library",
        )
        client = TestClient(create_app(_settings(env, generation_root)), base_url="http://127.0.0.1")
        # Resolved while the schema is still current, so the refusal below is
        # about the SCHEMA and never about a query the test could not build.
        query = _preview_query(env, client)
        # One migration behind is the state this surface must refuse: it never
        # migrates a database, so serving it would mean serving a schema this
        # build does not define.
        env.conn.execute("PRAGMA user_version = 1")
        env.conn.commit()
        database = env.tmp_path / "research.db"
        before = self._identity(database)

        responses = (
            client.get("/strategy-library"),
            client.get(f"/strategy-library/{_STRATEGY_ID}/versions/{env.version_id}"),
            client.get(
                f"/strategy-library/{_STRATEGY_ID}/versions/{env.version_id}/reuse-preview"
                f"?{query}"
            ),
        )

        assert [response.status_code for response in responses] == [503, 503, 503]
        for response in responses:
            body = response.json()
            assert set(body) == {"detail"}
            assert "never migrates" in body["detail"]
        assert self._identity(database) == before

    def test_a_missing_database_is_refused_without_creating_one(self, tmp_path: Path) -> None:
        generation_root = tmp_path / "var" / "generation"
        missing = tmp_path / "absent" / "research.db"
        settings = ApiSettings(
            db_path=missing,
            registry_path=tmp_path / "terminals.yaml",
            generation_root=generation_root,
        )
        client = TestClient(create_app(settings), base_url="http://127.0.0.1")

        response = client.get("/strategy-library")

        assert response.status_code == 503
        # A mistyped --db served as an empty install is the failure mode this
        # refusal exists for: nothing is created, so the typo stays visible.
        assert not missing.exists()
        assert not missing.parent.exists()


# --- the read-only surface carries no writer ----------------------------

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PREVIEW_SOURCE = _REPO_ROOT / "backend" / "src" / "rtb" / "strategy_library" / "preview.py"


class TestTheReadPathCarriesNoWriter:
    """The read-only modules must not import the write-capable surface.

    `preview.py` used to hold the confined materialization as well, which meant
    the module the API serves its library projections from imported
    `rtb.flow.authoring` -- the writer that every authored byte in this codebase
    goes through -- and the read-only claim rested on a docstring rather than on
    an import list. The materialization now lives in
    `rtb.strategy_library.materialization`, and these two checks pin both halves:
    the preview module has no such import, and importing it in a FRESH
    interpreter does not load the materialization module either.
    """

    def test_the_preview_module_imports_no_authoring_writer(self) -> None:
        source = _PREVIEW_SOURCE.read_text(encoding="utf-8")
        module_level = [
            line for line in source.splitlines() if line.startswith(("import ", "from "))
        ]

        assert not any("rtb.flow.authoring" in line for line in module_level), module_level
        assert not any("write_project_file" in line for line in module_level), module_level

    def test_serving_the_library_loads_no_materialization_writer(self) -> None:
        """A fresh interpreter: the read module pulls no writer module."""
        probe = (
            "import sys\n"
            "import rtb.strategy_library.preview as preview\n"
            "assert not hasattr(preview, 'write_project_file'), dir(preview)\n"
            "assert not hasattr(preview, 'AuthoringWorkspace'), dir(preview)\n"
            "assert 'rtb.strategy_library.materialization' not in sys.modules, sorted(\n"
            "    name for name in sys.modules if 'strategy_library' in name\n"
            ")\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(_REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=120,
        )

        assert result.returncode == 0, (
            "importing the read-only preview module loaded a writer "
            f"(stdout={result.stdout!r}, stderr={result.stderr!r})"
        )
