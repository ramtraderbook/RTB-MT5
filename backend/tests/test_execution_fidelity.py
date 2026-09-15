from __future__ import annotations

import json
import sqlite3

import pytest

from rtb.fidelity import (
    ExecutionFidelityPolicy,
    canonical_execution_fidelity_document,
    default_execution_fidelity,
    parse_execution_fidelity,
)
from rtb.optimization.models import FunnelSelectionResult
from rtb.storage import db, schema
from rtb.storage.funnel import FunnelCalibrationRepository


def _document() -> dict[str, object]:
    return json.loads(ExecutionFidelityPolicy().canonical_json())


def test_closed_policy_accepts_only_the_preregistered_funnel() -> None:
    assert default_execution_fidelity() == ExecutionFidelityPolicy()
    assert canonical_execution_fidelity_document() == _document()
    assert parse_execution_fidelity(_document()) == ExecutionFidelityPolicy()

    with pytest.raises(ValueError, match="must not be null"):
        parse_execution_fidelity(None)
    with pytest.raises(ValueError, match="JSON object"):
        parse_execution_fidelity("funnel-v1")

    changed = _document()
    changed["decisive"]["model"] = 1  # type: ignore[index]
    with pytest.raises(ValueError, match="closed funnel-v1"):
        parse_execution_fidelity(changed)


def test_funnel_selection_is_structurally_non_decisive() -> None:
    result = FunnelSelectionResult("a" * 64, "b" * 64, 0, "{}", "c" * 64)

    assert not hasattr(result, "require_decisive")
    assert "receipt" not in result.canonical_json()


def test_migration_058_installs_write_once_funnel_authorities() -> None:
    conn = db.connect(":memory:")

    assert schema.latest_version() >= 58
    assert 58 in dict(schema.MIGRATIONS)
    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    assert {
        "campaign_execution_fidelity_policies",
        "staged_selection_results",
        "decisive_revalidation_attempts",
        "funnel_calibration_results",
    } <= tables
    trigger_sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='trigger' "
        "AND name='decisive_revalidation_requires_model4'"
    ).fetchone()[0]
    assert "$.reservation_identity.model')=4" in trigger_sql
    assert "$.post_run_evidence.model')=4" in trigger_sql


def test_calibration_threshold_is_frozen_at_ten_and_seventy_percent() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE funnel_calibration_results "
        "(outcome TEXT NOT NULL, policy_sha256 TEXT NOT NULL)"
    )
    policy = ExecutionFidelityPolicy()
    repository = FunnelCalibrationRepository(conn)
    conn.executemany(
        "INSERT INTO funnel_calibration_results VALUES (?,?)",
        [("FIRST_PASS", policy.canonical_sha256())] * 6
        + [("SECOND_PASS", policy.canonical_sha256())] * 3,
    )
    assert repository.summary(policy).status == "CALIBRATING"

    conn.execute(
        "INSERT INTO funnel_calibration_results VALUES (?,?)",
        ("NONE_PASS", policy.canonical_sha256()),
    )
    summary = repository.summary(policy)
    assert summary.observations == 10
    assert summary.first_choice_pass_rate == 0.6
    assert summary.status == "REVIEW_REQUIRED"


def test_calibration_does_not_auto_fail_at_exactly_seventy_percent() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE funnel_calibration_results "
        "(outcome TEXT NOT NULL, policy_sha256 TEXT NOT NULL)"
    )
    policy = ExecutionFidelityPolicy()
    conn.executemany(
        "INSERT INTO funnel_calibration_results VALUES (?,?)",
        [("FIRST_PASS", policy.canonical_sha256())] * 7
        + [("SECOND_PASS", policy.canonical_sha256())] * 3,
    )

    assert FunnelCalibrationRepository(conn).summary(policy).status == "ACCEPTABLE"
