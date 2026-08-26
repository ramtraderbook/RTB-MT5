from __future__ import annotations

import dataclasses
import hashlib
import sqlite3

import pytest
from backend.tests import test_montecarlo_gate as gate_fixtures

from rtb.campaign.errors import AggregateMismatchError
from rtb.campaign.montecarlo_gate import evaluate_monte_carlo_gate
from rtb.robustness.engine import run_monte_carlo_with_visualization
from rtb.storage import db, schema
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    MonteCarloVisualizationArtifactRepository,
    TransitionLogRepository,
)


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _gate_inputs(conn: sqlite3.Connection, suffix: str):
    campaign = gate_fixtures._make_campaign(conn, campaign_id=f"camp_{suffix}")
    result, artifact = run_monte_carlo_with_visualization(
        gate_fixtures._series(), gate_fixtures._config()
    )
    real_dd = result.dd_p90 - 1.0
    candidate, backtest_id = gate_fixtures._make_candidate_at_sensitivity_passed(
        conn, campaign.id, candidate_id=f"cand_{suffix}", real_max_drawdown=real_dd
    )
    return campaign, candidate, backtest_id, real_dd, result, artifact


def _legacy_v29_campaign(conn: sqlite3.Connection, suffix: str):
    return CampaignRepository(conn).create(
        campaign_id=f"camp_{suffix}", spec_json="{}", limits=gate_fixtures._LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _evaluate(conn: sqlite3.Connection, values: tuple[object, ...]):
    campaign, candidate, backtest_id, real_dd, result, artifact = values
    return evaluate_monte_carlo_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=result,
        visualization=artifact,
        real_max_drawdown=real_dd,
        series=gate_fixtures._series(),
        config=gate_fixtures._config(),
        usage=gate_fixtures._SAFE_USAGE,
        now_utc="2020-06-01T00:00:00Z",
        backtest_id=backtest_id,
    )


def test_migration_029_to_030_is_additive_and_legacy_result_remains_valid() -> None:
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.execute("PRAGMA foreign_keys = ON")
    schema.apply_migrations(conn, target_version=29)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 29
    campaign = _legacy_v29_campaign(conn, "legacy")
    result, artifact = run_monte_carlo_with_visualization(
        gate_fixtures._series(), gate_fixtures._config()
    )
    real_dd = result.dd_p90 - 1.0
    candidate, backtest_id = gate_fixtures._make_candidate_at_sensitivity_passed(
        conn, campaign.id, candidate_id="cand_legacy", real_max_drawdown=real_dd
    )
    values = campaign, candidate, backtest_id, real_dd, result, artifact
    candidate, result = values[1], values[-2]
    MonteCarloResultRepository(conn).insert(
        candidate_id=candidate.id,
        passed=True,
        real_max_drawdown=values[3],
        result_json=result.to_json(),
        recorded_at_utc="x",
        backtest_id=values[2],
    )
    schema.apply_migrations(conn)
    assert schema.current_version(conn) == schema.latest_version()
    assert hashlib.sha256(dict(schema.MIGRATIONS)[30].encode()).hexdigest() == (
        "adf7fe9177fb8cbbb0b32469ef74394f5ebb98e023ddcba980f815141e788e13"
    )
    assert MonteCarloResultRepository(conn).get(candidate.id) is not None
    assert conn.execute("SELECT count(*) FROM monte_carlo_visualization_artifacts").fetchone() == (
        0,
    )


def test_repository_validates_hash_schema_and_bounds(conn: sqlite3.Connection) -> None:
    values = _gate_inputs(conn, "repo")
    _, candidate, _, _, result, artifact = values
    MonteCarloResultRepository(conn).insert(
        candidate_id=candidate.id,
        passed=True,
        real_max_drawdown=1.0,
        result_json=result.to_json(),
        recorded_at_utc="x",
    )
    repo = MonteCarloVisualizationArtifactRepository(conn)
    with pytest.raises(ValueError, match="schema"):
        repo.insert(
            candidate_id=candidate.id,
            schema_version=2,
            artifact_json=artifact.to_json(),
            artifact_sha256=artifact.sha256,
            created_at_utc="x",
        )
    with pytest.raises(ValueError, match="hash"):
        repo.insert(
            candidate_id=candidate.id,
            schema_version=1,
            artifact_json=artifact.to_json(),
            artifact_sha256="0" * 64,
            created_at_utc="x",
        )
    oversized = "x" * (2 * 1024 * 1024 + 1)
    with pytest.raises(ValueError, match="2 MiB"):
        repo.insert(
            candidate_id=candidate.id,
            schema_version=1,
            artifact_json=oversized,
            artifact_sha256=hashlib.sha256(oversized.encode()).hexdigest(),
            created_at_utc="x",
        )
    row = repo.insert(
        candidate_id=candidate.id,
        schema_version=1,
        artifact_json=artifact.to_json(),
        artifact_sha256=artifact.sha256,
        created_at_utc="x",
    )
    assert repo.get(candidate.id) == row


def test_artifact_is_one_to_one_immutable_and_replace_safe(conn: sqlite3.Connection) -> None:
    values = _gate_inputs(conn, "triggers")
    _evaluate(conn, values)
    for sql in (
        "UPDATE monte_carlo_visualization_artifacts SET schema_version=2",
        "DELETE FROM monte_carlo_visualization_artifacts",
        "INSERT OR REPLACE INTO monte_carlo_visualization_artifacts "
        "(candidate_id,schema_version,artifact_json,artifact_sha256,created_at_utc) "
        "SELECT candidate_id,schema_version,artifact_json,artifact_sha256,created_at_utc "
        "FROM monte_carlo_visualization_artifacts",
    ):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(sql)


def test_exact_rerun_rejects_artifact_mismatch_before_mutation(conn: sqlite3.Connection) -> None:
    values = list(_gate_inputs(conn, "mismatch"))
    artifact = values[-1]
    values[-1] = dataclasses.replace(
        artifact,
        observed=(artifact.observed[0], artifact.observed[1] + 1.0, *artifact.observed[2:]),
    )
    with pytest.raises(AggregateMismatchError):
        _evaluate(conn, tuple(values))
    candidate = values[1]
    assert MonteCarloResultRepository(conn).get(candidate.id) is None
    assert MonteCarloVisualizationArtifactRepository(conn).get(candidate.id) is None


def test_artifact_failure_rolls_back_result_transition_and_retry_succeeds(
    conn: sqlite3.Connection,
) -> None:
    values = _gate_inputs(conn, "rollback")
    candidate = values[1]
    conn.execute(
        "CREATE TRIGGER fail_artifact BEFORE INSERT ON monte_carlo_visualization_artifacts "
        "BEGIN SELECT RAISE(ABORT, 'forced artifact failure'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="forced artifact"):
        _evaluate(conn, values)
    assert MonteCarloResultRepository(conn).get(candidate.id) is None
    assert MonteCarloVisualizationArtifactRepository(conn).get(candidate.id) is None
    assert CandidateRepository(conn).get(candidate.candidate_id).state == "SENSITIVITY_PASSED"
    assert TransitionLogRepository(conn).list_for_campaign(candidate.campaign_id) == ()
    conn.execute("DROP TRIGGER fail_artifact")
    assert _evaluate(conn, values).state == "MONTE_CARLO_PASSED"
