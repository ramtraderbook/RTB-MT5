from __future__ import annotations

import json
from pathlib import Path

from rtb.final_results_sources import FinalResultsSource
from rtb.storage.final_results_report import list_multi_source_report_catalogue
from tests.test_api_final_results import _seed_catalog


def test_registry_requires_version_exact_keys_labels_and_scoped_api_campaign(
    tmp_path: Path,
) -> None:
    from rtb.final_results_sources import FinalResultsSourceError, load_final_results_sources

    root = tmp_path / "repo"
    root.mkdir()
    config = root / "config" / "sources.json"
    config.parent.mkdir()
    config.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "sources": [
                    {"id": "operational", "label": "Operational", "database": "api"},
                    {
                        "id": "pilot-006",
                        "label": "Verified pilot",
                        "database": "backend/pilot.db",
                        "campaign_id": "20260920-xauusd-h1-turtle-donchian-006",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    sources = load_final_results_sources(config, api_db_path=root / "research.db", repo_root=root)
    assert [(source.source_id, source.label) for source in sources] == [
        ("operational", "Operational"),
        ("pilot-006", "Verified pilot"),
    ]

    config.write_text(json.dumps({"schema_version": 2, "sources": []}), encoding="utf-8")
    try:
        load_final_results_sources(config, api_db_path=root / "research.db", repo_root=root)
    except FinalResultsSourceError as exc:
        assert "top-level keys" in str(exc)
    else:
        raise AssertionError("incomplete schema v2 registry was accepted")


def test_ordinary_loader_keeps_requiring_an_operational_path_for_api_source(
    tmp_path: Path,
) -> None:
    from rtb.final_results_sources import FinalResultsSourceError, load_final_results_sources

    root = tmp_path / "repo"
    root.mkdir()
    config = root / "config" / "sources.json"
    config.parent.mkdir()
    config.write_text(json.dumps({
        "schema_version": 1,
        "sources": [{"id": "operational", "label": "Operational", "database": "api"}],
    }), encoding="utf-8")
    operational = root / "research.db"
    sources = load_final_results_sources(config, api_db_path=operational, repo_root=root)
    assert [(source.source_id, source.path) for source in sources] == [
        ("operational", operational.resolve()),
    ]
    try:
        load_final_results_sources(config, api_db_path=None, repo_root=root)
    except FinalResultsSourceError as exc:
        assert "operational database path is unknown" in str(exc)
    else:
        raise AssertionError("unresolved operational api source was accepted by ordinary loading")


def test_multi_source_catalogue_keeps_candidate_collisions_distinct_and_read_only(
    tmp_path: Path,
) -> None:
    root = tmp_path / "root.db"
    pilot = tmp_path / "pilot.db"
    _seed_catalog(root)
    _seed_catalog(pilot)
    before = (root.read_bytes(), pilot.read_bytes())

    payload = list_multi_source_report_catalogue(
        (
            FinalResultsSource("operational", "Operational", root, None),
            FinalResultsSource("pilot", "Pilot", pilot, None),
        ),
        verdict=None,
        symbol=None,
        timeframe=None,
        campaign_id=None,
        search=None,
        limit=10,
        offset=0,
    )

    assert payload["total"] == 4
    assert {item["result_key"] for item in payload["items"]} == {
        "operational:cand_approved",
        "operational:candidate-rejected",
        "pilot:cand_approved",
        "pilot:candidate-rejected",
    }
    assert [entry["label"] for entry in payload["source_coverage"]] == ["Operational", "Pilot"]
    assert (root.read_bytes(), pilot.read_bytes()) == before


def test_coverage_retains_healthy_results_and_names_each_unavailable_cause(tmp_path: Path) -> None:
    root = tmp_path / "root.db"
    foreign = tmp_path / "foreign.db"
    _seed_catalog(root)
    foreign.write_bytes(b"not sqlite")
    payload = list_multi_source_report_catalogue(
        (
            FinalResultsSource("operational", "Operational", root, None),
            FinalResultsSource("missing", "Missing", tmp_path / "missing.db", None),
            FinalResultsSource("foreign", "Foreign", foreign, None),
            FinalResultsSource("scope", "Bad scope", root, "absent-campaign"),
        ),
        verdict=None,
        symbol=None,
        timeframe=None,
        campaign_id=None,
        search=None,
        limit=10,
        offset=0,
    )
    assert payload["total"] == 2
    assert [(entry["source_id"], entry["cause"]) for entry in payload["source_coverage"]] == [
        ("operational", None),
        ("missing", "missing"),
        ("foreign", "not_sqlite"),
        ("scope", "missing_campaign"),
    ]


def test_registry_artifact_roots_are_explicit_optional_and_confined(tmp_path: Path) -> None:
    import pytest

    from rtb.final_results_sources import FinalResultsSourceError, load_final_results_sources

    registry = tmp_path / "sources.json"

    def write(value: str) -> None:
        registry.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "sources": [
                        {
                            "id": "operational",
                            "label": "Operational",
                            "database": "api",
                            "artifact_root": value,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

    write("backend/var")
    assert (
        load_final_results_sources(
            registry, api_db_path=tmp_path / "snapshot.db", repo_root=tmp_path
        )[0].artifact_root
        == tmp_path / "backend" / "var"
    )
    for unsafe in ("../foreign", str(tmp_path.parent)):
        write(unsafe)
        with pytest.raises(FinalResultsSourceError):
            load_final_results_sources(
                registry, api_db_path=tmp_path / "snapshot.db", repo_root=tmp_path
            )


def test_schema_v2_discovers_exactly_one_confined_child_database_and_deduplicates_manual_path(
    tmp_path: Path,
) -> None:
    import sqlite3

    import pytest

    from rtb.final_results_sources import FinalResultsSourceError, load_final_results_sources

    pilots = tmp_path / "backend" / "var" / "pilots"
    pilot = pilots / "human-readable-directory" / "pilot.db"
    pilot.parent.mkdir(parents=True)
    sqlite3.connect(pilot).close()
    nested = pilot.parent / "nested" / "pilot.db"
    nested.parent.mkdir()
    sqlite3.connect(nested).close()
    sqlite3.connect(pilots / "pilot.db").close()
    registry = tmp_path / "sources.json"

    def write(value: dict[str, object]) -> None:
        registry.write_text(json.dumps(value), encoding="utf-8")

    write({
        "schema_version": 2,
        "sources": [{
            "id": "manual",
            "label": "Manual",
            "database": str(pilot.relative_to(tmp_path)),
        }],
        "discovery_roots": [{"root": "backend/var/pilots", "database": "pilot.db"}],
    })
    sources = load_final_results_sources(
        registry, api_db_path=tmp_path / "research.db", repo_root=tmp_path
    )
    assert [(source.source_id, source.path, source.discovered) for source in sources] == [
        ("manual", pilot.resolve(), False)
    ]

    write({
        "schema_version": 2,
        "sources": [],
        "discovery_roots": [{"root": "backend/var/pilots", "database": "pilot.db"}],
    })
    discovered = load_final_results_sources(
        registry, api_db_path=tmp_path / "research.db", repo_root=tmp_path
    )
    assert len(discovered) == 1
    assert discovered[0].path == pilot.resolve()
    assert discovered[0].discovered is True
    assert discovered[0].label.endswith("human-readable-directory")
    assert discovered[0].source_id.isascii()
    assert discovered[0].source_id.startswith("discovered-")
    stable_id = discovered[0].source_id
    pilot.parent.rename(pilots / "different-directory")
    renamed = load_final_results_sources(
        registry, api_db_path=tmp_path / "research.db", repo_root=tmp_path
    )
    assert renamed[0].source_id == stable_id
    assert renamed[0].label.endswith("different-directory")

    write({
        "schema_version": 2,
        "sources": [],
        "discovery_roots": [{"root": "backend/var/pilots", "database": "../pilot.db"}],
    })
    with pytest.raises(FinalResultsSourceError, match="filename"):
        load_final_results_sources(
            registry, api_db_path=tmp_path / "research.db", repo_root=tmp_path
        )


def test_discovery_refuses_symlink_escapes(tmp_path: Path) -> None:
    import os

    import pytest

    from rtb.final_results_sources import FinalResultsSourceError, load_final_results_sources

    outside = tmp_path / "outside"
    outside.mkdir()
    pilots = tmp_path / "backend" / "var" / "pilots"
    pilots.mkdir(parents=True)
    linked = pilots / "escape"
    try:
        os.symlink(outside, linked, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlink unavailable: {exc}")
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({
        "schema_version": 2,
        "sources": [],
        "discovery_roots": [{"root": "backend/var/pilots", "database": "pilot.db"}],
    }), encoding="utf-8")
    with pytest.raises(FinalResultsSourceError, match="escapes"):
        load_final_results_sources(
            registry, api_db_path=tmp_path / "research.db", repo_root=tmp_path
        )


def test_healthy_zero_result_discoveries_do_not_clutter_coverage(tmp_path: Path) -> None:
    import sqlite3

    from rtb.final_results_sources import load_final_results_sources
    from rtb.storage.schema import apply_migrations

    pilots = tmp_path / "backend" / "var" / "pilots"
    empty = pilots / "empty" / "pilot.db"
    empty.parent.mkdir(parents=True)
    with sqlite3.connect(empty) as conn:
        apply_migrations(conn)
    malformed = pilots / "malformed" / "pilot.db"
    malformed.parent.mkdir()
    malformed.write_text("not sqlite", encoding="utf-8")
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({
        "schema_version": 2,
        "sources": [],
        "discovery_roots": [{"root": "backend/var/pilots", "database": "pilot.db"}],
    }), encoding="utf-8")
    sources = load_final_results_sources(
        registry, api_db_path=tmp_path / "research.db", repo_root=tmp_path
    )
    payload = list_multi_source_report_catalogue(
        sources,
        verdict=None,
        symbol=None,
        timeframe=None,
        campaign_id=None,
        search=None,
        limit=10,
        offset=0,
    )
    assert payload["total"] == 0
    assert [(item["available"], item["cause"]) for item in payload["source_coverage"]] == [
        (False, "not_sqlite")
    ]
