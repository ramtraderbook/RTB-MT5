"""Per-strategy RUN usage in the federated catalogue (feature
`strategy-library-catalogue`, T2).

The catalogue tells an operator WHERE an EA was already run -- campaign, symbol,
timeframe -- and whether that RUN reached a completed final evaluation, without
restating any performance figure. Everything here is SELECT-only; a database
whose library tables cannot be read reports `None` (unknown), never an empty
list that would read as "never used".
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.storage import final_results_report
from rtb.strategy_library import run_usage
from rtb.strategy_library.run_usage import project_run_usage
from tests.test_strategy_library_preview import (
    _CAMPAIGN_ID,
    _CANDIDATE_ID,
    _DESIGN_ID,
    _SYMBOL,
    _TIMEFRAME,
    _build_env,
)

_STRATEGY_ID = f"strategy-{_DESIGN_ID}"


class _Evaluation:
    """The identity fields the report source check compares."""

    def __init__(self, candidate_id: str, campaign_id: str) -> None:
        self.candidate_id = candidate_id
        self.campaign_id = campaign_id


class _Final:
    """The two fields the projection reads from a completed final evaluation."""

    def __init__(self, verdict: str) -> None:
        self.verdict = verdict


def test_an_authored_run_is_listed_from_its_own_technical_evidence(tmp_path: Path) -> None:
    env = _build_env(tmp_path, checks={"compile": "passed", "static": "passed"})

    runs = project_run_usage(env.conn, _STRATEGY_ID)

    assert runs == [{
        "campaign_id": _CAMPAIGN_ID,
        "candidate_id": _CANDIDATE_ID,
        "symbol": _SYMBOL,
        "timeframe": _TIMEFRAME,
        "final_verdict": None,
    }]


def test_a_strategy_with_no_recorded_use_has_an_empty_list(tmp_path: Path) -> None:
    env = _build_env(tmp_path, checks={"compile": "passed"})

    assert project_run_usage(env.conn, "strategy-never-registered") == []


def test_unreadable_library_tables_are_unknown_not_empty(tmp_path: Path) -> None:
    bare = sqlite3.connect(tmp_path / "bare.db")

    assert project_run_usage(bare, _STRATEGY_ID) is None


def test_a_completed_final_evaluation_names_its_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _build_env(tmp_path, checks={"compile": "passed"})
    monkeypatch.setattr(
        run_usage, "get_final_evaluation",
        lambda conn, candidate_id: _Final("rejected") if candidate_id == _CANDIDATE_ID else None,
    )

    (run,) = project_run_usage(env.conn, _STRATEGY_ID)

    assert run["final_verdict"] == "rejected"


def test_the_projection_writes_nothing(tmp_path: Path) -> None:
    env = _build_env(tmp_path, checks={"compile": "passed", "static": "passed"})
    before = env.conn.total_changes

    project_run_usage(env.conn, _STRATEGY_ID)

    assert env.conn.total_changes == before
    assert not env.conn.in_transaction


def _client(env, tmp_path: Path, registry: Path | None) -> TestClient:
    generation_root = tmp_path / "var" / "generation"
    settings = ApiSettings(
        db_path=env.tmp_path / "research.db",
        registry_path=env.tmp_path / "terminals.yaml",
        generation_root=generation_root,
        final_results_sources_path=registry,
    )
    return TestClient(create_app(settings), base_url="http://127.0.0.1")


def _env_with_shared_root(tmp_path: Path):
    generation_root = tmp_path / "var" / "generation"
    return _build_env(
        tmp_path,
        checks={"compile": "passed", "static": "passed"},
        artifact_root=generation_root.parent / "strategy-library",
    )


def _catalogue_strategy(client: TestClient) -> dict[str, object]:
    response = client.get("/strategy-library?include_sources=true")
    assert response.status_code == 200, response.text
    (group,) = [item for item in response.json()["strategies"]
                if item["library_strategy_id"] == _STRATEGY_ID]
    return group


def test_the_catalogue_carries_runs_and_links_completed_ones_to_final_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _env_with_shared_root(tmp_path)
    registry = tmp_path / "final-results-sources.json"
    registry.write_text(json.dumps({"schema_version": 2, "sources": [
        {"id": "operational", "label": "Operational", "database": "api"},
    ], "discovery_roots": []}), encoding="utf-8")
    monkeypatch.setattr(run_usage, "get_final_evaluation", lambda conn, cid: _Final("approved"))
    # The report serves this RUN: its own read model finds the completed evaluation.
    monkeypatch.setattr(final_results_report, "get_final_evaluation",
                        lambda conn, cid: _Evaluation(cid, _CAMPAIGN_ID))

    group = _catalogue_strategy(_client(env, tmp_path, registry))

    assert group["runs"] == [{
        "campaign_id": _CAMPAIGN_ID, "candidate_id": _CANDIDATE_ID, "symbol": _SYMBOL,
        "timeframe": _TIMEFRAME, "final_verdict": "approved",
        "final_results_source": "operational",
    }]


def test_a_report_that_cannot_serve_the_run_gets_no_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Schema-incompatible or out-of-scope report sources must not yield a dead link."""
    env = _env_with_shared_root(tmp_path)
    registry = tmp_path / "final-results-sources.json"
    registry.write_text(json.dumps({"schema_version": 2, "sources": [
        {"id": "operational", "label": "Operational", "database": "api",
         "campaign_id": "20260923-another-campaign-001"},
    ], "discovery_roots": []}), encoding="utf-8")
    monkeypatch.setattr(run_usage, "get_final_evaluation", lambda conn, cid: _Final("approved"))
    monkeypatch.setattr(final_results_report, "get_final_evaluation",
                        lambda conn, cid: _Evaluation(cid, _CAMPAIGN_ID))

    (run,) = _catalogue_strategy(_client(env, tmp_path, registry))["runs"]

    assert run["final_verdict"] == "approved"
    assert run["final_results_source"] is None


def test_a_run_without_a_final_evaluation_gets_no_report_link(tmp_path: Path) -> None:
    env = _env_with_shared_root(tmp_path)
    registry = tmp_path / "final-results-sources.json"
    registry.write_text(json.dumps({"schema_version": 2, "sources": [
        {"id": "operational", "label": "Operational", "database": "api"},
    ], "discovery_roots": []}), encoding="utf-8")

    (run,) = _catalogue_strategy(_client(env, tmp_path, registry))["runs"]

    assert run["final_verdict"] is None
    assert run["final_results_source"] is None


def test_an_unknown_report_registry_keeps_runs_without_links(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _env_with_shared_root(tmp_path)
    monkeypatch.setattr(run_usage, "get_final_evaluation", lambda conn, cid: _Final("approved"))

    (run,) = _catalogue_strategy(_client(env, tmp_path, tmp_path / "missing.json"))["runs"]

    assert run["final_verdict"] == "approved"
    assert run["final_results_source"] is None


def test_the_default_array_answer_also_carries_runs(tmp_path: Path) -> None:
    env = _env_with_shared_root(tmp_path)
    response = _client(env, tmp_path, None).get("/strategy-library")

    assert response.status_code == 200, response.text
    (group,) = [item for item in response.json() if item["library_strategy_id"] == _STRATEGY_ID]
    assert [run["campaign_id"] for run in group["runs"]] == [_CAMPAIGN_ID]


@pytest.mark.parametrize("include_sources", [False, True])
def test_a_positive_inconclusive_final_evaluation_is_listed_not_a_500(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, include_sources: bool
) -> None:
    """A v4 OOS ending in CANDIDATE_POSITIVE_INCONCLUSIVE is a completed final
    evaluation; the catalogue must report it rather than fail the whole listing."""
    env = _env_with_shared_root(tmp_path)
    monkeypatch.setattr(run_usage, "get_final_evaluation",
                        lambda conn, cid: _Final("positive_inconclusive"))

    response = _client(env, tmp_path, None).get(
        "/strategy-library" + ("?include_sources=true" if include_sources else "")
    )

    assert response.status_code == 200, response.text
    body = response.json()
    groups = body["strategies"] if include_sources else body
    (group,) = [item for item in groups if item["library_strategy_id"] == _STRATEGY_ID]
    (run,) = group["runs"]
    assert run["final_verdict"] == "positive_inconclusive"
