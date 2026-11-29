"""HTTP coverage for successful origin schema-validation reuse."""

import os
import sqlite3

import pytest

from rtb.strategy_library import catalogue_origins
from rtb.strategy_library.origins import register_origin
from tests.test_api_strategy_library import (
    _external_catalogue,
    _register_pending_in,
)
from tests.test_api_strategy_library import (
    shared_catalogue as shared_catalogue,
)


@pytest.fixture
def origin(request):
    primary, client, root = request.getfixturevalue("shared_catalogue")
    external = _external_catalogue(primary.tmp_path, root)
    registration = register_origin(conn=external.conn, artifact_root=root)
    assert registration is not None
    return client, external, registration


def test_unchanged_origin_reuses_validation_and_preserves_bytes(origin, monkeypatch):
    client, _, _ = origin
    calls = []
    real = catalogue_origins.require_library_tables

    def counted(conn, *, detail=False):
        calls.append(detail)
        return real(conn, detail=detail)

    monkeypatch.setattr(catalogue_origins, "require_library_tables", counted)
    first = client.get('/strategy-library?include_sources=true')
    second = client.get('/strategy-library?include_sources=true')
    assert first.status_code == second.status_code == 200
    assert first.content == second.content
    assert calls == [False]


def test_wal_index_changes_reuse_validation_but_wal_writes_invalidate(origin, monkeypatch):
    client, external, registration = origin
    assert external.conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    calls = []
    real = catalogue_origins.require_library_tables

    def counted(conn, *, detail=False):
        calls.append(detail)
        return real(conn, detail=detail)

    monkeypatch.setattr(catalogue_origins, "require_library_tables", counted)
    first = client.get('/strategy-library?include_sources=true')
    shm = external.tmp_path / 'research.db-shm'
    info = shm.stat()
    os.utime(shm, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000_000))
    second = client.get('/strategy-library?include_sources=true')
    assert first.status_code == second.status_code == 200
    assert first.content == second.content
    assert calls == [False]

    _register_pending_in(external, pending_id='pending-wal', library_strategy_id='strategy-wal')
    third = client.get('/strategy-library?include_sources=true')
    assert third.status_code == 200
    assert any(item['library_strategy_id'] == 'strategy-wal'
               and item['origin_key'] == registration.origin_key
               for item in third.json()['strategies'])
    assert calls == [False, False]


def test_same_fingerprint_different_schema_snapshot_is_revalidated(origin, monkeypatch):
    _, external, _ = origin
    assert external.conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    path = str(external.tmp_path / "research.db")
    old_reader = sqlite3.connect(path)
    new_reader = sqlite3.connect(path)
    try:
        old_reader.execute("BEGIN")
        old_cookie = old_reader.execute("PRAGMA schema_version").fetchone()[0]
        with sqlite3.connect(path) as writer:
            writer.execute("DROP TABLE strategy_library_strategies")
        new_reader.execute("BEGIN")
        new_cookie = new_reader.execute("PRAGMA schema_version").fetchone()[0]
        assert old_cookie != new_cookie
        fingerprint = catalogue_origins._schema_fingerprint(path, detail=False)
        assert fingerprint is not None
        monkeypatch.setattr(catalogue_origins, "_schema_fingerprint", lambda *a, **kw: fingerprint)

        catalogue_origins._require_cached_library_tables(old_reader, path, detail=False)
        with pytest.raises(catalogue_origins.CatalogueOriginError) as error:
            catalogue_origins._require_cached_library_tables(new_reader, path, detail=False)
        assert error.value.reason == "origin_schema_unusable"
    finally:
        old_reader.close()
        new_reader.close()


def test_changed_database_revalidates_and_shows_new_row(origin, monkeypatch):
    client, external, registration = origin
    calls = []
    real = catalogue_origins.require_library_tables

    def counted(conn, *, detail=False):
        calls.append(detail)
        return real(conn, detail=detail)

    monkeypatch.setattr(catalogue_origins, "require_library_tables", counted)
    assert client.get('/strategy-library?include_sources=true').status_code == 200
    _register_pending_in(external, pending_id='pending-new', library_strategy_id='strategy-new')
    response = client.get('/strategy-library?include_sources=true')
    assert response.status_code == 200
    assert any(
        x['library_strategy_id'] == 'strategy-new' and x['origin_key'] == registration.origin_key
        for x in response.json()['strategies']
    )
    assert calls == [False, False]


def test_missing_and_replaced_database_remain_unavailable(origin):
    client, external, registration = origin
    assert client.get('/strategy-library?include_sources=true').json()['partial'] is False
    external.conn.close()
    path = external.tmp_path / 'research.db'
    path.rename(path.with_suffix('.original'))
    missing = client.get('/strategy-library?include_sources=true').json()
    sqlite3.connect(path).close()
    replaced = client.get('/strategy-library?include_sources=true').json()
    for body in (missing, replaced):
        assert body['partial'] is True
        assert body['unavailable_origins'] == [
            {'origin_key': registration.origin_key, 'reason': 'origin_reference_unusable'}
        ]


def test_failure_is_not_cached(origin, monkeypatch):
    client, _, registration = origin
    real = catalogue_origins.require_library_tables
    calls = []

    def fail_once(conn, *, detail=False):
        calls.append(detail)
        if len(calls) == 1:
            raise catalogue_origins.CatalogueOriginError('origin_schema_unusable', 'test')
        return real(conn, detail=detail)

    monkeypatch.setattr(catalogue_origins, 'require_library_tables', fail_once)
    first = client.get('/strategy-library?include_sources=true').json()
    second = client.get('/strategy-library?include_sources=true').json()
    assert first['unavailable_origins'] == [
        {'origin_key': registration.origin_key, 'reason': 'origin_schema_unusable'}
    ]
    assert second['partial'] is False
    assert calls == [False, False]


def test_unreadable_registered_schema_keeps_the_same_reason(origin):
    client, external, registration = origin
    external.conn.close()
    path = external.tmp_path / "research.db"
    with path.open("r+b") as stream:
        stream.write(b"not a database!!")
    before = path.read_bytes()

    response = client.get("/strategy-library?include_sources=true")

    assert response.status_code == 200
    assert response.json()["unavailable_origins"] == [
        {"origin_key": registration.origin_key, "reason": "origin_schema_unusable"}
    ]
    assert path.read_bytes() == before
