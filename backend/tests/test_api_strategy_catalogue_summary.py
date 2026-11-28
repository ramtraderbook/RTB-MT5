"""Public summary and on-demand qualification are separate read-only projections."""

import shutil
import sqlite3

import pytest

from rtb.strategy_library.authority import DurableVersionAuthority
from rtb.strategy_library.preview import StrategyLibraryPreviewService
from tests.test_api_strategy_library import durable_only as durable_only


def _not_called(*_args, **_kwargs):
    pytest.fail("This read must not verify detailed evidence for the whole library")


def test_summary_lists_signed_durable_identity_without_loading_qualification(
    durable_only, monkeypatch,
):
    result, _, client, _ = durable_only
    with monkeypatch.context() as guard:
        guard.setattr(DurableVersionAuthority, "load", _not_called)
        response = client.get("/strategy-library/summary")
    assert response.status_code == 200, response.text
    doc = response.json()
    (strategy,) = [row for row in doc["strategies"] if row["origin_key"] is None]
    assert strategy["library_strategy_id"] == result.library_strategy_id
    (version,) = strategy["versions"]
    assert version["version_id"] == result.version_id
    assert version["manifest_sha256"] == result.manifest_sha256
    assert "qualified" not in version
    assert "technical_qualification" not in version
    assert "supported_inputs" not in version
    legacy = client.get("/strategy-library?include_sources=true")
    assert legacy.status_code == 200
    (source,) = [row for row in legacy.json()["strategies"] if row["origin_key"] is None]
    assert source["versions"][0]["qualified"] is True


def _use_local_origin(durable_only, tmp_path):
    result, _, client, root = durable_only
    shutil.copyfile(tmp_path / "origin.db", tmp_path / "research.db")
    return result, client, root


def test_summary_prefers_local_native_history_over_broken_durable_copy(durable_only, tmp_path):
    result, client, root = _use_local_origin(durable_only, tmp_path)
    (root / "authority-commits" / f"{result.version_id}.00000001.json").write_bytes(b"{}")
    response = client.get("/strategy-library/summary")
    assert response.status_code == 200, response.text
    assert any(row["library_strategy_id"] == result.library_strategy_id
               for row in response.json()["strategies"])


def test_summary_does_not_decode_local_historical_evidence(durable_only, tmp_path):
    result, client, _ = _use_local_origin(durable_only, tmp_path)
    with sqlite3.connect(tmp_path / "research.db") as conn:
        triggers = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' "
            "AND tbl_name='strategy_library_technical_evidence'"
        ).fetchall()
        for (name,) in triggers:
            conn.execute('DROP TRIGGER "' + name.replace('"', '""') + '"')
        (digest,) = conn.execute(
            "SELECT detail_sha256 FROM strategy_library_technical_evidence WHERE version_id = ? "
            "LIMIT 1", (result.version_id,),
        ).fetchone()
        conn.create_function("rtb_sha256", 1, lambda _: digest, deterministic=True)
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute("UPDATE strategy_library_technical_evidence SET detail_json = 'not-json', "
                     "detail_sha256 = ? WHERE id = (SELECT MIN(id) "
                     "FROM strategy_library_technical_evidence WHERE version_id = ?)",
                     (digest, result.version_id))
    response = client.get("/strategy-library/summary")
    assert response.status_code == 200, response.text
    assert any(row["library_strategy_id"] == result.library_strategy_id
               for row in response.json()["strategies"])


def test_version_qualification_does_not_load_the_catalogue(durable_only, monkeypatch):
    result, _, client, _ = durable_only
    monkeypatch.setattr(StrategyLibraryPreviewService, "list_library", _not_called)
    path = f"/strategy-library/{result.library_strategy_id}/versions/{result.version_id}"
    response = client.get(f"{path}/qualification")
    assert response.status_code == 200, response.text
    assert response.json() == {"version_id": result.version_id, "qualified": True}
    wrong_strategy = client.get(
        f"/strategy-library/another/versions/{result.version_id}/qualification"
    )
    assert wrong_strategy.status_code == 404
