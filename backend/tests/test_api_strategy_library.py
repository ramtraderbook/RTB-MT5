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
import os
import sqlite3
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.storage.schema import latest_version
from rtb.strategy_library.origins import register_origin
from tests.test_strategy_library_preview import (
    _CAMPAIGN_ID,
    _DESIGN_ID,
    _PROFILE_WINDOWS,
    _build_env,
    _Env,
    _store_profile,
)

_STRATEGY_ID = f"strategy-{_DESIGN_ID}"

_PENDING_ONLY_STRATEGY_ID = f"{_STRATEGY_ID}-pending"
"""A strategy that exists ONLY as a pending registration in the EXTERNAL database.

Distinct from `_STRATEGY_ID` on purpose: one origin must contribute a published
strategy AND one whose metadata is unconfirmed, and the pending one resolves to
no version at all -- which is what `resolved_version_id: null` below pins.
"""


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


def test_registered_workspace_source_is_visible_before_publication(tmp_path: Path) -> None:
    from rtb.strategy_library.origins import register_origin_workspace

    generation_root = tmp_path / "var" / "generation"
    env = _build_env(tmp_path, publish=False)
    workspace = generation_root / _DESIGN_ID
    experts = workspace / "Experts"
    experts.mkdir(parents=True)
    source = experts / "preview-fixture-strategy.mq5"
    source.write_text("// authored source", encoding="utf-8")
    artifact_root = generation_root.parent / "strategy-library"
    register_origin_workspace(
        conn=env.conn, artifact_root=artifact_root, workspace_root=generation_root
    )
    client = TestClient(create_app(_settings(env, generation_root)), base_url="http://127.0.0.1")

    response = client.get("/strategy-library?include_sources=true")

    assert response.status_code == 200
    (strategy,) = response.json()["strategies"]
    assert strategy["library_strategy_id"] == _STRATEGY_ID
    assert strategy["authorship"] == "authored_draft"
    assert strategy["workspace_directory"] == str(workspace.resolve())
    assert strategy["versions"] == []
    assert strategy["name"] is None
    assert "authored source" not in response.text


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
            "/strategy-library/summary": ["get"],
            "/strategy-library/{library_strategy_id}/versions/{version_id}": ["get"],
            "/strategy-library/{library_strategy_id}/versions/{version_id}/qualification": ["get"],
            "/strategy-library/{library_strategy_id}/versions/{version_id}/export.zip": ["get"],
            "/strategy-library/{library_strategy_id}/versions/{version_id}/reuse-preview": [
                "get"
            ],
        } == library_paths


# --- federated origins: the shared catalogue ------------------------------


def _without_origin(group: dict[str, object]) -> dict[str, object]:
    """One strategy group minus the ADDITIVE origin tag, for a like-for-like compare.

    The tag is the only part of a group that a second origin changes, so stripping
    it measures "the primary is unchanged" instead of asserting it.
    """
    return {key: value for key, value in group.items() if key != "origin_key"}


def _leaked(document: str, text: str) -> bool:
    """Whether `text` appears in a JSON body, ESCAPED or raw.

    On Windows a path is mostly backslashes and `json.dumps` doubles every one,
    so testing only the raw form would make a path-leak assertion vacuous --
    the kind of check that passes while proving nothing.
    """
    return text in document or json.dumps(text)[1:-1] in document


@pytest.fixture
def shared_catalogue(tmp_path: Path) -> tuple[_Env, TestClient, Path]:
    """The PRIMARY serving database, its API client, and the SHARED artifact root.

    The third value is the root the API derives from ITS OWN settings
    (`default_library_artifact_root(settings.generation_root)`), so
    `<root>/origins` is where a trusted `register_origin()` call and this API
    must agree without either being told about the other. No request names it.
    """
    generation_root = tmp_path / "var" / "generation"
    shared_root = generation_root.parent / "strategy-library"
    env = _build_env(
        tmp_path,
        checks={"compile": "passed", "static": "passed"},
        artifact_root=shared_root,
    )
    client = TestClient(
        create_app(_settings(env, generation_root)), base_url="http://127.0.0.1"
    )
    return env, client, shared_root


def _external_catalogue(tmp_path: Path, artifact_root: Path) -> _Env:
    """A SECOND catalogue database, synthesised independently in its own directory.

    Its own `research.db`, its own campaign/design/library rows and its OWN
    version id (`-ext`): nothing is copied, moved or seeded from the primary, and
    the only thing the two share is the artifact root an origin reference makes
    followable.
    """
    external_root = tmp_path / "external"
    external_root.mkdir()
    return _build_env(
        external_root,
        checks={"compile": "passed", "static": "passed"},
        artifact_root=artifact_root,
        version_suffix="-ext",
    )


def _colliding_catalogue(
    tmp_path: Path, artifact_root: Path, *, checks: dict[str, str]
) -> _Env:
    """A second catalogue whose version id COLLIDES with the primary's.

    Its own directory, its own `research.db`, its own evidence, with
    `version_suffix` deliberately left at its default so the two databases state
    the SAME `version_id` with DIFFERENT technical evidence. A distinct id would
    let a dossier answered from the wrong source look right; this one can only
    be right if the selector actually decided.
    """
    root = tmp_path / "collision"
    root.mkdir()
    return _build_env(root, checks=checks, artifact_root=artifact_root)


def _register_pending_in(
    env: _Env, *, pending_id: str, library_strategy_id: str
) -> None:
    """One pending registration in `env`'s OWN database, through the real writer."""
    from rtb.storage.strategy_library import StrategyLibraryPublicationRepository

    StrategyLibraryPublicationRepository(env.conn).register_pending_registration(
        pending_id=pending_id,
        library_strategy_id=library_strategy_id,
        design_id=_DESIGN_ID,
        campaign_id=_CAMPAIGN_ID,
        candidate_id="20260923-preview-cand-001",
        # A provenance digest no version in that database carries, which is what
        # makes the item UNRESOLVED: completion is defined by a version existing
        # for the digest, so a re-used digest would resolve it by accident.
        provenance_sha256="e" * 64,
        authored_source_sha256="a" * 64,
        missing_metadata=("name", "strategy_description"),
        reason="user-confirmed publication metadata is incomplete: name, strategy_description",
        created_at_utc="2026-09-24T00:00:00Z",
    )
    env.conn.commit()


def _broken_origin(tmp_path: Path, artifact_root: Path, *, remove_file: bool) -> str:
    """Register an origin whose database cannot be read; return its opaque key.

    Two honest failures: a database that no longer exists at the reference's own
    path, and one that exists but carries none of the library tables this
    projection reads. Both go through the TRUSTED writer, so the REFERENCE is a
    real one and only its target is unusable -- never a hand-written allowlist.
    """
    root = tmp_path / ("gone" if remove_file else "bare")
    root.mkdir()
    database = root / "catalogue.db"
    handle = sqlite3.connect(database)
    registration = register_origin(conn=handle, artifact_root=artifact_root)
    handle.close()
    assert registration is not None
    if remove_file:
        # RENAMED, not deleted: the bytes stay on disk and nothing is destroyed.
        database.rename(root / "catalogue.db.moved")
    return registration.origin_key


class TestTheCatalogueFederatesARegisteredOrigin:
    """`GET /strategy-library` serves the primary database PLUS its origins.

    A publication from another durable database records an opaque origin
    reference in the SHARED artifact root, and this projection is what makes it
    visible to an operator who was never pointed at that database. Nothing is
    copied, merged, ATTACHed or migrated to serve it.
    """

    @pytest.mark.parametrize("stale", [True, False], ids=["replaced-db", "read-budget"])
    def test_catalogue_budgets_database_reads_not_stale_references(
        self,
        shared_catalogue: tuple[_Env, TestClient, Path],
        monkeypatch: pytest.MonkeyPatch,
        stale: bool,
    ) -> None:
        from rtb.strategy_library import catalogue, catalogue_origins, run_usage
        from tests.test_strategy_library_run_usage import _Final

        primary, client, shared_root = shared_catalogue
        first = register_origin(conn=primary.conn, artifact_root=shared_root)
        external = _external_catalogue(primary.tmp_path, shared_root)
        last = register_origin(conn=external.conn, artifact_root=shared_root)
        assert first is not None and last is not None
        # A registry reference to a different physical file still at the same path
        # must be reported, but must not spend the external database-read budget.
        path = primary.tmp_path / "previous.db"
        predecessor = sqlite3.connect(path)
        before = register_origin(conn=predecessor, artifact_root=shared_root)
        predecessor.close()
        assert before is not None
        if stale:
            path.rename(path.with_suffix(".original"))
            sqlite3.connect(path).close()

        keys = [before.origin_key, first.origin_key, last.origin_key]
        real_scandir = os.scandir

        def scandir(directory):
            entries = real_scandir(directory)
            if directory != last.descriptor_path.parent:
                return entries
            with entries:
                by_key = {entry.name: entry for entry in entries}
            return nullcontext([by_key[f"{key}.json"] for key in keys])

        monkeypatch.setattr(os, "scandir", scandir)
        monkeypatch.setattr(catalogue_origins, "MAX_ORIGIN_REFERENCES", 1)
        monkeypatch.setattr(catalogue, "MAX_ORIGIN_REFERENCES", 1)
        external_path = external.tmp_path / "research.db"
        monkeypatch.setattr(
            run_usage,
            "get_final_evaluation",
            lambda conn, _: _Final("rejected")
            if Path(conn.execute("PRAGMA database_list").fetchone()[2]) == external_path
            else None,
        )
        artifacts = {p: p.read_bytes() for p in (path, external_path, last.descriptor_path)}

        response = client.get("/strategy-library?include_sources=true")

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["partial"] is True
        assert [row["origin_key"] for row in body["strategies"] if row["origin_key"] is None] == [
            None
        ]
        recent = [row for row in body["strategies"] if row["origin_key"] == last.origin_key]
        if stale:
            (strategy,) = recent
            assert strategy["versions"][0]["version_id"] == external.version_id
            assert [run["final_verdict"] for run in strategy["runs"]] == ["rejected"]
            assert body["unavailable_origins"] == [
                {"origin_key": before.origin_key, "reason": "origin_reference_unusable"}
            ]
        else:
            assert len(recent) == int(last.origin_key < before.origin_key)
            expected = [{"origin_key": None, "reason": "origin_registry_limit_exceeded"}]
            if not recent:
                expected.insert(0, {
                    "origin_key": before.origin_key, "reason": "origin_schema_unusable",
                })
            assert body["unavailable_origins"] == expected
        assert all(path.read_bytes() == content for path, content in artifacts.items())

    def test_an_invalid_registered_path_is_isolated_from_both_gets(
        self, shared_catalogue: tuple[_Env, TestClient, Path],
    ) -> None:
        primary, client, shared_root = shared_catalogue
        dossier = f"/strategy-library/{_STRATEGY_ID}/versions/{primary.version_id}"
        expected = client.get(dossier)
        assert expected.status_code == 200
        external = _external_catalogue(primary.tmp_path, shared_root)
        registration = register_origin(conn=external.conn, artifact_root=shared_root)
        assert registration is not None
        path = registration.descriptor_path
        descriptor = json.loads(path.read_bytes())
        descriptor["database_path"] += "\x00"
        content = json.dumps(descriptor).encode("utf-8")
        path.write_bytes(content)

        response = client.get("/strategy-library?include_sources=true")
        assert response.status_code == 200
        body = response.json()
        assert body["partial"] is True
        assert [row["origin_key"] for row in body["strategies"]] == [None]
        assert body["unavailable_origins"] == [
            {"origin_key": registration.origin_key, "reason": "origin_reference_unusable"}
        ]
        actual = client.get(dossier)
        assert (actual.status_code, actual.content) == (expected.status_code, expected.content)
        assert path.read_bytes() == content

    def test_an_external_published_and_pending_strategy_become_visible(
        self, shared_catalogue: tuple[_Env, TestClient, Path]
    ) -> None:
        primary, client, shared_root = shared_catalogue
        external = _external_catalogue(primary.tmp_path, shared_root)
        _register_pending_in(
            external,
            pending_id="pending-ext-0001",
            library_strategy_id=_PENDING_ONLY_STRATEGY_ID,
        )
        registration = register_origin(conn=external.conn, artifact_root=shared_root)
        assert registration is not None

        response = client.get("/strategy-library")

        assert response.status_code == 200, response.text
        groups = response.json()
        assert isinstance(groups, list), (
            "the DEFAULT answer must stay the aggregate ARRAY: the source-health envelope is "
            f"opt-in via include_sources=true, and this is what it answered instead: {groups!r}"
        )
        assert len(groups) == 3, (
            "the catalogue answered the primary database only: the strategy published and "
            "registered from another origin is invisible, and so is its pending "
            "registration (groups="
            f"{[group.get('library_strategy_id') for group in groups]})"
        )
        external_groups = [
            group for group in groups if group.get("origin_key") == registration.origin_key
        ]
        by_identifier = {group["library_strategy_id"]: group for group in external_groups}
        # The SOURCE's own identity travels with the entry: its name, and its own
        # version id, neither of which the primary database holds.
        published = by_identifier[_STRATEGY_ID]
        assert published["name"] == "Turtle Donchian H1 Long"
        assert [version["version_id"] for version in published["versions"]] == [
            external.version_id
        ]
        pending_group = by_identifier[_PENDING_ONLY_STRATEGY_ID]
        assert pending_group["name"] is None
        (pending,) = pending_group["pending_registrations"]
        assert pending["missing_metadata"] == ["name", "strategy_description"]
        assert pending["resolved_version_id"] is None
        # Opaque identity only: no origin's database path is ever a projection.
        # A blanket ".db" refusal is deliberately NOT asserted here: a filename
        # or human-authored metadata may legitimately contain that token, so it
        # is not a privacy contract. The origin's own private path and its
        # `database_path` key name ARE.
        flattened = json.dumps(response.json())
        assert "database_path" not in flattened
        assert not _leaked(flattened, str(shared_root))
        assert not _leaked(flattened, str(primary.tmp_path))

    def test_two_origins_listing_the_same_strategy_stay_separate(
        self, shared_catalogue: tuple[_Env, TestClient, Path]
    ) -> None:
        primary, client, shared_root = shared_catalogue
        before = client.get("/strategy-library").json()
        external = _external_catalogue(primary.tmp_path, shared_root)
        registration = register_origin(conn=external.conn, artifact_root=shared_root)

        after = client.get("/strategy-library").json()

        assert len(after) == 2, (
            "the same library identity published from a second database produced "
            f"{len(after)} group(s) instead of two separate origin-tagged ones"
        )
        external_groups = [
            group for group in after if group.get("origin_key") == registration.origin_key
        ]
        assert len(external_groups) == 1, (
            "no group is tagged with the second origin's opaque key, so the two databases' "
            "identical strategy identities cannot be told apart"
        )
        (external_group,) = external_groups
        # The SAME library identity from two databases is two entries, never one
        # merged entry: fusing them would let one origin's version stand in for
        # another's, which is the identity merge this feature forbids.
        assert external_group["library_strategy_id"] == _STRATEGY_ID
        assert [version["version_id"] for version in external_group["versions"]] == [
            external.version_id
        ]
        assert [
            _without_origin(group)
            for group in after
            if group.get("origin_key") != registration.origin_key
        ] == [_without_origin(group) for group in before]

    def test_registering_the_primary_database_itself_adds_no_duplicate(
        self, shared_catalogue: tuple[_Env, TestClient, Path]
    ) -> None:
        primary, client, shared_root = shared_catalogue
        before = client.get("/strategy-library").json()
        registration = register_origin(conn=primary.conn, artifact_root=shared_root)
        assert registration is not None

        after = client.get("/strategy-library").json()

        # The primary appears ONCE. An origin naming the database already being
        # served is skipped by IDENTITY, never appended as a second group.
        assert [_without_origin(group) for group in after] == [
            _without_origin(group) for group in before
        ]

    def test_an_origin_marked_a_migration_behind_is_not_dropped(
        self, shared_catalogue: tuple[_Env, TestClient, Path]
    ) -> None:
        primary, client, shared_root = shared_catalogue
        external = _external_catalogue(primary.tmp_path, shared_root)
        registration = register_origin(conn=external.conn, artifact_root=shared_root)
        # SCHEMA MARKER ONLY, limitation stated rather than hidden: this rewrites
        # `user_version` on a CURRENT-schema database. It proves an origin is not
        # gated on the global latest version, which would hide every archive
        # behind the next unrelated migration. It does NOT prove a genuine
        # historical database is readable, and none is claimed here.
        external.conn.execute(f"PRAGMA user_version = {latest_version() - 1}")
        external.conn.commit()

        groups = client.get("/strategy-library").json()

        external_groups = [
            group for group in groups if group.get("origin_key") == registration.origin_key
        ]
        assert len(external_groups) == 1, (
            "an origin marked one schema version behind was dropped instead of read: gating "
            "an origin on the global latest version hides every archive behind the next "
            "unrelated migration"
        )
        (external_group,) = external_groups
        assert [version["version_id"] for version in external_group["versions"]] == [
            external.version_id
        ]

    @pytest.mark.parametrize(
        "remove_file", [True, False], ids=["missing_file", "no_library_schema"]
    )
    def test_an_unusable_origin_is_reported_and_the_primary_still_works(
        self,
        shared_catalogue: tuple[_Env, TestClient, Path],
        remove_file: bool,
    ) -> None:
        primary, client, shared_root = shared_catalogue
        broken_key = _broken_origin(
            primary.tmp_path, shared_root, remove_file=remove_file
        )
        # The DEFAULT answer stays the aggregate array; source HEALTH is opt-in
        # and this request is the only thing that changes shape.
        assert isinstance(client.get("/strategy-library").json(), list)

        response = client.get("/strategy-library", params={"include_sources": "true"})

        # Availability is PER ORIGIN and partial: an origin this build cannot
        # read must not take the primary catalogue down with it, and must not
        # borrow a qualifier it never measured.
        assert response.status_code == 200, response.text
        body = response.json()
        assert isinstance(body, dict), (
            "Missing opt-in catalogue source-health envelope: include_sources=true must "
            "answer {strategies, unavailable_origins, partial}, and the default array shape "
            f"came back instead ({body!r})"
        )
        assert _STRATEGY_ID in json.dumps(body["strategies"]), (
            "the primary catalogue entries disappeared with a broken origin"
        )
        assert body["partial"] is True
        unavailable = body["unavailable_origins"]
        assert len(unavailable) == 1, (
            "expected exactly the one registered origin this build cannot read; a per-primary-"
            f"group duplicate or a dropped entry is a different fault ({unavailable!r})"
        )
        (entry,) = unavailable
        assert entry["origin_key"] == broken_key, (
            "the unusable origin is not reported by its opaque key, so the operator cannot "
            "tell 'nothing was ever published here' from 'something is here and I cannot "
            "see it'"
        )
        # A reason, not a diagnostic dump: non-empty, and the entry carries
        # NOTHING that names the origin's database. The literal reason text is
        # not pinned -- no invented reason code -- and the entry shape is the
        # decided {origin_key, reason}, which is what structurally refuses a
        # path field. A blanket ".db" refusal is NOT asserted: it is not a
        # privacy contract and human metadata may legitimately contain it.
        assert entry["reason"].strip()
        assert set(entry) == {"origin_key", "reason"}
        flattened = json.dumps(body)
        assert "database_path" not in flattened
        assert not _leaked(flattened, str(shared_root))
        assert not _leaked(flattened, str(primary.tmp_path))


# --- the dossier and action routing of a federated origin -----------------


class TestOriginBoundStrategyDossiers:
    """A dossier is answered by the source it is asked FOR, or not at all.

    The catalogue already lists every registered origin, and the DOSSIER is
    where that origin was previously lost: the detail route resolved against the
    served database only, so an external version was a wrong-database 404 and a
    COLLIDING version id answered with the primary's own evidence.
    `origin_key` is the same opaque selector the listing tags each group with --
    never a path, and never a reason to fall back to the primary.
    """

    def test_an_external_version_is_read_from_its_own_origin(
        self, shared_catalogue: tuple[_Env, TestClient, Path]
    ) -> None:
        primary, client, shared_root = shared_catalogue
        external = _external_catalogue(primary.tmp_path, shared_root)
        registration = register_origin(conn=external.conn, artifact_root=shared_root)
        assert registration is not None

        response = client.get(
            f"/strategy-library/{_STRATEGY_ID}/versions/{external.version_id}",
            params={"origin_key": registration.origin_key},
        )

        assert response.status_code == 200, (
            "an external version answers 404: the dossier route ignores the origin selector "
            "and resolves only against the database this process serves "
            f"({response.status_code}: {response.text})"
        )
        body = response.json()
        assert body["strategy"]["origin_key"] == registration.origin_key
        assert body["version"]["version_id"] == external.version_id
        assert {item["check_kind"] for item in body["evidence"]} == {
            "compile",
            "static",
            "smoke",
            "semantic",
        }
        # Same opaqueness as the listing: an origin's own location is never a
        # projection, and neither database's private root is quoted.
        flattened = json.dumps(body)
        assert "database_path" not in flattened
        assert not _leaked(flattened, str(shared_root))
        assert not _leaked(flattened, str(primary.tmp_path))

    def test_a_colliding_version_id_is_answered_by_the_selected_origin(
        self, shared_catalogue: tuple[_Env, TestClient, Path]
    ) -> None:
        primary, client, shared_root = shared_catalogue
        colliding = _colliding_catalogue(
            primary.tmp_path,
            shared_root,
            checks={"compile": "failed", "static": "passed"},
        )
        registration = register_origin(conn=colliding.conn, artifact_root=shared_root)
        assert registration is not None
        # The ambiguity is REAL: the same version id, opposite compile verdicts,
        # and the primary's own copy is still the passing one.
        assert colliding.version_id == primary.version_id
        assert _version_detail(primary, client)["version"]["checks"]["compile"] == "passed"

        response = client.get(
            f"/strategy-library/{_STRATEGY_ID}/versions/{primary.version_id}",
            params={"origin_key": registration.origin_key},
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["version"]["version_id"] == primary.version_id
        assert body["version"]["checks"]["compile"] == "failed", (
            "the selector was ignored and the PRIMARY dossier answered: this version id is a "
            "failed compile in the source that was asked for and a passing one in the "
            f"database this process serves ({body['version']['checks']!r})"
        )
        compile_evidence = [
            item for item in body["evidence"] if item["check_kind"] == "compile"
        ]
        assert [item["state"] for item in compile_evidence] == ["failed"]

    @pytest.mark.parametrize(
        "which", ["primary_only_version", "absent_version"], ids=["primary_only", "absent"]
    )
    def test_a_selected_origin_never_falls_back_to_the_primary(
        self, shared_catalogue: tuple[_Env, TestClient, Path], which: str
    ) -> None:
        primary, client, shared_root = shared_catalogue
        external = _external_catalogue(primary.tmp_path, shared_root)
        registration = register_origin(conn=external.conn, artifact_root=shared_root)
        assert registration is not None
        version = primary.version_id if which == "primary_only_version" else "v-no-such-version"

        response = client.get(
            f"/strategy-library/{_STRATEGY_ID}/versions/{version}",
            params={"origin_key": registration.origin_key},
        )

        assert response.status_code == 404, (
            f"a version the selected origin does not hold answered {response.status_code}: "
            "serving the primary's copy under another source's selector is a cross-origin "
            f"substitution ({response.text})"
        )
        body = response.json()
        assert set(body) == {"detail"}
        assert primary.version_id not in json.dumps(body)

    def test_an_unusable_origin_is_503_and_never_the_primary_dossier(
        self, shared_catalogue: tuple[_Env, TestClient, Path]
    ) -> None:
        primary, client, shared_root = shared_catalogue
        # Well-formed and nothing is registered under it, which is the shape a
        # stale link or a lost descriptor has: unavailable, not absent.
        unknown = "c" * 64

        response = client.get(
            f"/strategy-library/{_STRATEGY_ID}/versions/{primary.version_id}",
            params={"origin_key": unknown},
        )

        assert response.status_code == 503, (
            "a well-formed selector naming no registered origin answered "
            f"{response.status_code}: falling back to the primary serves the wrong source's "
            f"dossier under an opaque key ({response.text})"
        )
        body = response.json()
        assert set(body) == {"detail"}
        assert isinstance(body["detail"], str)
        assert primary.version_id not in json.dumps(body)
        assert not _leaked(json.dumps(body), str(shared_root))

    @pytest.mark.parametrize(
        "selector",
        ["../bad", "C" * 64, "c" * 63, "c" * 65, "not-a-key"],
        ids=["traversal", "uppercase", "short", "long", "words"],
    )
    def test_a_malformed_origin_selector_is_refused_before_any_lookup(
        self, shared_catalogue: tuple[_Env, TestClient, Path], selector: str
    ) -> None:
        primary, client, shared_root = shared_catalogue

        response = client.get(
            f"/strategy-library/{_STRATEGY_ID}/versions/{primary.version_id}",
            params={"origin_key": selector},
        )

        assert response.status_code == 422, (
            f"a selector {selector!r} is not an opaque origin key and answered "
            f"{response.status_code}: an ignored selector is a dossier from the wrong source "
            f"({response.text})"
        )
        body = response.json()
        assert set(body) == {"detail"}
        assert primary.version_id not in json.dumps(body)
        assert not _leaked(json.dumps(body), str(shared_root))

    def test_an_external_reuse_preview_is_refused_as_unsupported(
        self,
        shared_catalogue: tuple[_Env, TestClient, Path],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        primary, client, shared_root = shared_catalogue
        external = _external_catalogue(primary.tmp_path, shared_root)
        registration = register_origin(conn=external.conn, artifact_root=shared_root)
        assert registration is not None
        evaluated: list[object] = []

        from rtb.strategy_library import preview as preview_module

        original = preview_module.StrategyLibraryPreviewService.preview_reuse

        def _spy(self: object, request: object) -> object:
            # Delegating on purpose: a poison that raised would turn the current
            # wrong-database answer into a server error, and what is being
            # measured is THAT the evaluator never runs, not that it cannot.
            evaluated.append(request)
            return original(self, request)

        monkeypatch.setattr(
            preview_module.StrategyLibraryPreviewService, "preview_reuse", _spy
        )

        response = client.get(
            f"/strategy-library/{_STRATEGY_ID}/versions/{external.version_id}/reuse-preview",
            params={"origin_key": registration.origin_key},
        )

        assert response.status_code == 409, (
            "evaluation across origins is not authorized and answered "
            f"{response.status_code} instead of an explicit unsupported refusal "
            f"({response.text})"
        )
        assert evaluated == [], (
            "the external reuse preview ran the compatibility evaluator -- and therefore the "
            "profile lookup -- before refusing"
        )
        body = response.json()
        assert set(body) == {"detail"}
        assert body["detail"].strip()
        assert not _leaked(json.dumps(body), str(shared_root))
        assert not _leaked(json.dumps(body), str(primary.tmp_path))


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


# --- T4b2a: a durable-only version previews over HTTP by version id and pin ---


@pytest.fixture
def durable_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A version retained in the API's own library root whose origin is closed."""
    import rtb.storage.evidence as evidence_module
    from rtb.flow.generation import DEFAULT_KERNEL_ROOT
    from rtb.storage import db
    from rtb.storage.strategy_library import StrategyLibraryArtifactStore
    from rtb.strategy_library.authority import DurableVersionAuthority
    from tests import test_strategy_library_preview as pv
    from tests import test_strategy_library_publication as pub

    monkeypatch.setattr(evidence_module, "_local_authority_path",
                        lambda: tmp_path / "isolated-local-authority" / "authority.json")
    generation_root = tmp_path / "var" / "generation"
    shared_root = generation_root.parent / "strategy-library"
    monkeypatch.setattr(pub, "_artifacts",
                        lambda _tmp: StrategyLibraryArtifactStore(shared_root))
    origin = db.connect(tmp_path / "origin.db")
    _service, result, _smoke = pub._published_with_native_smoke(origin, tmp_path)
    DurableVersionAuthority(shared_root).retain(
        origin, version_id=result.version_id, workspace_root=pub._workspace_root(tmp_path),
        kernel_root=DEFAULT_KERNEL_ROOT)
    origin.close()
    target = db.connect(tmp_path / "research.db")
    profile_id, _ = pv._store_profile(target)
    target.close()
    settings = ApiSettings(db_path=tmp_path / "research.db",
                           registry_path=tmp_path / "terminals.yaml",
                           generation_root=generation_root)
    client = TestClient(create_app(settings), base_url="http://127.0.0.1")
    return result, profile_id, client, shared_root


def _durable_preview_url(result, profile_id: int, **overrides) -> str:
    params = {"expected_manifest_sha256": result.manifest_sha256, "symbol": "EURUSD",
              "timeframe": "M15", "profile_id": profile_id}
    params.update(overrides)
    return (f"/strategy-library/{result.library_strategy_id}/versions/{result.version_id}"
            f"/reuse-preview?{urlencode({k: v for k, v in params.items() if v is not None})}")


def test_a_durable_only_version_previews_over_http_without_an_origin_key(durable_only) -> None:
    result, profile_id, client, _root = durable_only

    response = client.get(_durable_preview_url(result, profile_id))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["version_id"] == result.version_id and body["qualified"] is True


def test_an_explicit_origin_key_is_still_refused_with_409(durable_only) -> None:
    result, profile_id, client, _root = durable_only

    response = client.get(_durable_preview_url(result, profile_id, origin_key="a" * 64))

    from rtb.api.routes.strategy_library import _ORIGIN_REUSE_UNSUPPORTED_DETAIL

    assert response.status_code == 409
    assert response.json()["detail"] == _ORIGIN_REUSE_UNSUPPORTED_DETAIL


def test_an_unverifiable_durable_source_is_a_409_with_no_path(durable_only) -> None:
    result, profile_id, client, root = durable_only
    commit = next((root / "authority-commits").glob("*.00000001.json"))
    commit.write_bytes(commit.read_bytes().replace(b'"sequence":1', b'"sequence":2', 1))

    response = client.get(_durable_preview_url(result, profile_id))

    assert response.status_code == 409
    assert str(root) not in response.text and "authority-commits" not in response.text
