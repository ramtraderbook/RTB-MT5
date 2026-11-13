"""Existing stable-EA revision route; synthetic origins, no MT5 or real publication."""
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.storage import db
from rtb.strategy_library.preview import StrategyLibraryPreviewService
from tests import test_strategy_library_authored_account as aa
from tests import test_strategy_library_durable_reuse as du
from tests import test_strategy_library_publication as pub
from tests import test_strategy_library_source_resolution as sr
from tests.test_strategy_library_durable_reuse import (  # noqa: F401
    _no_real_local_authority,
    _verified_semantic_example,
    unreachable_origins,
)

pytestmark = pytest.mark.usefixtures("unreachable_origins")


def test_two_new_authorships_keep_one_logical_ea_and_preserve_first_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    artifact_factory = pub._artifacts
    monkeypatch.setattr(pub, "_artifacts", lambda _root: artifact_factory(shared))
    original_register = pub._register
    original_publish = pub._published_with_native_smoke
    authority = du._durable(shared)
    versions = []
    first_snapshot = None
    for revision, timestamp in enumerate((pub._NOW, pub._LATER), start=1):
        origin_root = tmp_path / f"origin-{revision}"
        origin_root.mkdir()
        assert not (origin_root / "origin.db").exists()
        source = pub._GOOD_SOURCE + f"\n// Synthetic revision {revision}: distinct source proof.\n"

        def register_source(*args, _source=source, **kwargs):
            return original_register(*args, **{**kwargs, "source": _source})

        def publish_revision(*args, _revision=revision, **kwargs):
            # Fixture-only metadata confirmation; never a real operator declaration.
            metadata = dataclasses.replace(
                pub._METADATA, version_description=f"Synthetic revision {_revision}.")
            return original_publish(*args, **{**kwargs, "metadata": metadata})

        with monkeypatch.context() as patch:
            patch.setattr(pub, "_register", register_source)
            patch.setattr(pub, "_published_with_native_smoke", publish_revision)
            patch.setattr(pub, "_NOW", timestamp)
            origin, result = du._origin(origin_root, retain=False)
            try:
                aa._retain(authority, origin, origin_root, result)
            finally:
                origin.close()
        versions.append(result)
        if revision == 1:
            first_snapshot = authority.load(result.version_id)

    assert versions[0].version_id != versions[1].version_id
    assert versions[0].provenance_sha256 != versions[1].provenance_sha256
    assert versions[0].library_strategy_id == versions[1].library_strategy_id
    after = authority.load(versions[0].version_id)
    assert after.version == first_snapshot.version
    assert after.strategy == first_snapshot.strategy
    assert after.qualification == first_snapshot.qualification
    assert authority.load(versions[1].version_id).strategy.created_at_utc != (
        first_snapshot.strategy.created_at_utc
    )
    primary = db.connect(tmp_path / "empty-primary.db")
    try:
        service = StrategyLibraryPreviewService(
            primary, artifact_root=sr._root(shared), kernel_root=DEFAULT_KERNEL_ROOT,
            durable_authority=authority,
        )
        (entry,) = service.list_library()
        assert entry.library_strategy_id == versions[0].library_strategy_id
        assert entry.name == pub._METADATA.name
        assert entry.description == pub._METADATA.strategy_description
        assert {item.version_id for item in entry.versions} == {
            item.version_id for item in versions
        }
        assert all(item.qualified for item in entry.versions)
        # Discovery is SELECT-only; it must not seed the new RUN's catalogue.
        assert primary.execute("SELECT count(*) FROM campaigns").fetchone()[0] == 0
        assert primary.execute(
            "SELECT count(*) FROM strategy_library_strategies"
        ).fetchone()[0] == 0
    finally:
        primary.close()
