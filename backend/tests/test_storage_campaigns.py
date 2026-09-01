"""Tests for migration 002 and `rtb.storage.campaigns` (PR1, Phase 1-2 of
change `phase-4-campaign-state-machine`).

Covers spec `oos-write-once-lock` DB-trigger scenarios (structural,
raw-SQL-bypass proofs — deliberately writing straight to the tables via
`conn.execute`, on purpose, to prove the invariants hold even when every
repository is skipped) and spec `campaign-limits` requirement "Every
Campaign MUST Declare All Six Limits at Creation".

Mandatory RED tests (tasks 1.1, 1.3, 2.1, 2.3): written before migration
002 and `rtb.storage.campaigns` existed. At that point every test in
this file failed at collection (`ModuleNotFoundError:
No module named 'rtb.storage.campaigns'`), since `campaigns.py` did not
exist and migration 002 was not yet appended to `schema.MIGRATIONS`
(`db.connect(":memory:")` only reached `user_version = 1`, so the
`campaigns`/`candidates`/`oos_results`/`transition_log` tables referenced
here did not exist either). They now pass against `schema.py` (migration
002) and `campaigns.py` (task 1.2, 2.2).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    OOSResultRepository,
)
from rtb.storage.errors import (
    InvalidCampaignWindowError,
    InvalidCandidateStateError,
    MissingLimitsError,
    OOSWriteOnceViolationError,
    SchemaDowngradeError,
)

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_001", limits=None):
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=limits if limits is not None else _LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _make_candidate(
    conn: sqlite3.Connection,
    campaign_row_id: int,
    *,
    candidate_id: str = "cand_001",
    state: str = "IDEA",
):
    return CandidateRepository(conn).create(
        campaign_id=campaign_row_id,
        candidate_id=candidate_id,
        state=state,
        params_json="{}",
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _optimize(conn: sqlite3.Connection, candidate_row_id: int) -> None:
    """Force-set a freshly-created (`IDEA`) candidate to `OPTIMIZED` via a
    raw `UPDATE` -- change `phase-4b-resilience-hardening` (WU-4)
    migration 003 requires the candidate to be OPTIMIZED (and owned by
    the campaign named in the row, which every caller here already
    satisfies) AT THE MOMENT of the `oos_results` INSERT, mirroring what
    the legitimate `record_oos_result()` path does (insert the evidence
    while the candidate is still OPTIMIZED, THEN advance its state).
    `CandidateRepository.create()` itself only ever accepts the
    legitimate initial state (`IDEA`) -- this raw `UPDATE` is the
    test-only way to reach `OPTIMIZED` without going through the full
    state machine.

    Migration 010 (change `phase-9b-candidate-optimization`) requires a
    same-candidate `passed=1` `optimization_results` row to exist BEFORE
    this UPDATE (the `candidates_optimized_requires_passed_result`
    evidence-required trigger) -- a raw evidence row is inserted first,
    the test-only equivalent of `evaluate_optimization_gate()`'s own
    insert-before-update discipline."""
    conn.execute(
        "UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate_row_id,)
    )
    conn.execute(
        "INSERT INTO optimization_results (candidate_id, pass_number, base_params_json, "
        "grid_points_json, grid_metrics_json, scores_json, objective_name, best_index, "
        "best_params_json, best_score, evaluation_from_utc, evaluation_to_utc, passed, "
        "recorded_at_utc) VALUES (?, 1, '{}', '[]', '[]', '[]', "
        "'net_profit_over_max_drawdown', 0, '{}', 1.0, '2020-01-01', '2020-06-30', 1, "
        "'2020-01-01T00:00:00Z')",
        (candidate_row_id,),
    )
    conn.execute("UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate_row_id,))


def _insert_raw_oos_result(
    conn: sqlite3.Connection, *, campaign_id: int, candidate_id: int, passed: int = 1
) -> None:
    conn.execute(
        "INSERT INTO oos_results "
        "(campaign_id, candidate_id, backtest_id, passed, metrics_json, recorded_at_utc) "
        "VALUES (?, ?, NULL, ?, '{}', '2020-01-01T00:00:00Z')",
        (campaign_id, candidate_id, passed),
    )


def _insert_raw_walk_forward_result(
    conn: sqlite3.Connection, *, candidate_id: int, passed: int = 1
) -> None:
    """Change `state-machine-structural-hardening`: migration 008's
    `walk_forward_results_insert_requires_oos_passed_candidate` trigger
    requires the candidate to be `OUT_OF_SAMPLE_PASSED` AT THE MOMENT of
    this INSERT -- callers must insert this row BEFORE advancing the
    candidate to `WALK_FORWARD_PASSED`, mirroring the real gate's own
    insert-before-update ordering (the "correctly-staged raw staircase")."""
    conn.execute(
        "INSERT INTO walk_forward_results (candidate_id, fold_windows_json, "
        "fold_metrics_json, profitable_fold_fraction, max_fold_profit_share, passed, "
        "provenance_json, provenance_sha256, recorded_at_utc) "
        "VALUES (?, '[]', '[]', 1.0, 0.2, ?, ?, ?, '2020-01-01T00:00:00Z')",
        (
            candidate_id,
            passed,
            '{"test":"walk-forward"}',
            "a1d9bcf08edf4a76518f228b987fe8ad0893a064e70ae372acecb8d053779575",
        ),
    )


def _insert_raw_sensitivity_result(
    conn: sqlite3.Connection, *, candidate_id: int, passed: int = 1
) -> None:
    """Same staircase discipline as `_insert_raw_walk_forward_result()`,
    for migration 045's
    `sensitivity_results_insert_requires_optimized_or_walk_forward_passed_candidate`
    trigger -- this legacy helper stages candidates at
    `WALK_FORWARD_PASSED`, which remains an allowed insert state."""
    conn.execute(
        "INSERT INTO sensitivity_results (candidate_id, base_params_json, "
        "grid_points_json, grid_metrics_json, robust_point_fraction, "
        "baseline_net_profit, evaluation_from_utc, evaluation_to_utc, passed, "
        "recorded_at_utc) VALUES (?, '{}', '[]', '[]', 1.0, 10.0, '2020-01-01', "
        "'2020-05-31', ?, '2020-01-01T00:00:00Z')",
        (candidate_id, passed),
    )


def _insert_raw_monte_carlo_result(
    conn: sqlite3.Connection, *, candidate_id: int, passed: int = 1
) -> None:
    """Same staircase discipline as `_insert_raw_walk_forward_result()`,
    for migration 008's
    `monte_carlo_results_insert_requires_sensitivity_passed_candidate`
    trigger -- the candidate must be `SENSITIVITY_PASSED` at insert
    time."""
    conn.execute(
        "INSERT INTO monte_carlo_results (candidate_id, backtest_id, passed, "
        "real_max_drawdown, result_json, recorded_at_utc) VALUES (?, NULL, ?, 10.0, "
        "'{}', '2020-01-01T00:00:00Z')",
        (candidate_id, passed),
    )


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


class TestMigration002Foundation:
    """Spec scenario: migration applied on Phase 3 schema -> schema_version
    increments, existing strategies/backtests/deals unchanged (task 1.3).

    Version assertions use `>= 2` / `schema.latest_version()` rather than
    a hardcoded `2` (change `phase-4b-resilience-hardening`, WU-4, added
    migration 003 on top -- a fresh connect now reaches version 3; these
    tests only assert migration 002's own tables/behavior, not an exact
    schema version)."""

    def test_fresh_connect_reaches_version_2_with_new_tables(
        self, conn: sqlite3.Connection
    ) -> None:
        assert schema.current_version(conn) >= 2
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        assert tables >= {"campaigns", "candidates", "oos_results", "transition_log"}
        # Phase 1-3 tables are still present — migration 002 is additive only.
        assert tables >= {"strategies", "backtests", "deals", "baselines"}

    def test_migration_002_leaves_phase3_tables_and_data_untouched(self, tmp_path: Path) -> None:
        db_path = tmp_path / "phase3_then_4.sqlite3"
        conn1 = sqlite3.connect(str(db_path))
        conn1.execute("PRAGMA foreign_keys = ON")
        schema.apply_migrations(conn1, target_version=1)
        conn1.execute(
            "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
            "timeframe, created_at_utc) VALUES (?, ?, ?, ?, ?, ?)",
            ("ea_gamma", 1, 100003, "EURUSD", "H1", "2026-01-01T00:00:00Z"),
        )
        conn1.commit()
        conn1.close()

        conn2 = db.connect(db_path)  # migrates 1 -> 2

        rows = conn2.execute("SELECT strategy_id FROM strategies").fetchall()
        assert rows == [("ea_gamma",)]
        assert schema.current_version(conn2) >= 2

    def test_reapplying_migration_002_on_open_connection_is_noop(
        self, conn: sqlite3.Connection
    ) -> None:
        version_before = schema.current_version(conn)

        result = schema.apply_migrations(conn)

        assert result == version_before == schema.latest_version()

    def test_downgrade_from_2_to_1_raises_without_mutating_version(
        self, conn: sqlite3.Connection
    ) -> None:
        version_before = schema.current_version(conn)

        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=1)

        assert schema.current_version(conn) == version_before


class TestOOSResultsWriteOnceTriggers:
    """Spec `oos-write-once-lock`, requirement "OOS Result Rows Are
    Write-Once at the Database Layer" — raw-SQL bypass proofs (task 1.1)."""

    def test_raw_update_of_recorded_oos_result_is_rejected(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_upd")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_upd")
        _optimize(conn, candidate.id)
        _insert_raw_oos_result(conn, campaign_id=campaign.id, candidate_id=candidate.id)
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE oos_results SET passed = 0 WHERE campaign_id = ?", (campaign.id,)
            )

        row = conn.execute(
            "SELECT passed FROM oos_results WHERE campaign_id = ?", (campaign.id,)
        ).fetchone()
        assert row[0] == 1

    def test_raw_delete_of_recorded_oos_result_is_rejected(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_del")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_del")
        _optimize(conn, candidate.id)
        _insert_raw_oos_result(conn, campaign_id=campaign.id, candidate_id=candidate.id)
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM oos_results WHERE campaign_id = ?", (campaign.id,))

        row = conn.execute(
            "SELECT id FROM oos_results WHERE campaign_id = ?", (campaign.id,)
        ).fetchone()
        assert row is not None

    def test_second_oos_result_insert_for_same_campaign_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_second")
        candidate1 = _make_candidate(conn, campaign.id, candidate_id="cand_a")
        candidate2 = _make_candidate(conn, campaign.id, candidate_id="cand_b")
        _optimize(conn, candidate1.id)
        _insert_raw_oos_result(conn, campaign_id=campaign.id, candidate_id=candidate1.id)
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            _insert_raw_oos_result(
                conn, campaign_id=campaign.id, candidate_id=candidate2.id, passed=0
            )

        count = conn.execute(
            "SELECT COUNT(*) FROM oos_results WHERE campaign_id = ?", (campaign.id,)
        ).fetchone()[0]
        assert count == 1


class TestCandidateInsertBlockedAfterCampaignOOS:
    """Spec `oos-write-once-lock`, requirement "Touching the OOS Closes
    Candidate Generation for the Campaign" (task 1.1)."""

    def test_candidate_insert_after_campaign_oos_row_exists_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_block_insert")
        candidate1 = _make_candidate(conn, campaign.id, candidate_id="cand_block_1")
        _optimize(conn, candidate1.id)
        _insert_raw_oos_result(conn, campaign_id=campaign.id, candidate_id=candidate1.id)
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO candidates (campaign_id, candidate_id, state, params_json, "
                "generation, optimization_passes, parameter_count, complexity_score, "
                "created_at_utc) VALUES (?, 'cand_block_2', 'IDEA', '{}', 1, 0, 5, 1.0, "
                "'2020-01-01T00:00:00Z')",
                (campaign.id,),
            )

        count = conn.execute(
            "SELECT COUNT(*) FROM candidates WHERE campaign_id = ?", (campaign.id,)
        ).fetchone()[0]
        assert count == 1


class TestCandidateFrozenAfterOwnOOSResult:
    """Spec `oos-write-once-lock`, requirement "An Evaluated Candidate Is
    Immutable" (task 1.1)."""

    def test_candidate_non_state_column_update_after_own_oos_result_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_freeze")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_freeze")
        _optimize(conn, candidate.id)
        _insert_raw_oos_result(conn, campaign_id=campaign.id, candidate_id=candidate.id)
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                'UPDATE candidates SET params_json = \'{"mutated": true}\' WHERE id = ?',
                (candidate.id,),
            )

        row = conn.execute(
            "SELECT params_json FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "{}"

    def test_candidate_state_regression_to_pre_oos_state_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_regress")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_regress")
        _optimize(conn, candidate.id)
        _insert_raw_oos_result(conn, campaign_id=campaign.id, candidate_id=candidate.id)
        conn.execute(
            "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?",
            (candidate.id,),
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,)
            )

        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "OUT_OF_SAMPLE_PASSED"


class TestTransitionLogAppendOnly:
    """Spec `campaign-state-machine` design decision "transition_log
    append-only (its own RAISE triggers)" (task 1.1)."""

    def test_transition_log_update_is_rejected(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_log_upd")
        conn.execute(
            "INSERT INTO transition_log (campaign_id, candidate_id, from_state, to_state, "
            "reason, occurred_at_utc) VALUES (?, NULL, 'ACTIVE', 'ACTIVE', 'created', "
            "'2020-01-01T00:00:00Z')",
            (campaign.id,),
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE transition_log SET reason = 'tampered' WHERE campaign_id = ?",
                (campaign.id,),
            )

    def test_transition_log_delete_is_rejected(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_log_del")
        conn.execute(
            "INSERT INTO transition_log (campaign_id, candidate_id, from_state, to_state, "
            "reason, occurred_at_utc) VALUES (?, NULL, 'ACTIVE', 'ACTIVE', 'created', "
            "'2020-01-01T00:00:00Z')",
            (campaign.id,),
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM transition_log WHERE campaign_id = ?", (campaign.id,))


class TestMissingLimitsRejected:
    """Spec `campaign-limits`, requirement "Every Campaign MUST Declare
    All Six Limits at Creation" (task 2.1)."""

    @pytest.mark.parametrize("missing_key", sorted(_LIMITS))
    def test_missing_limit_key_raises_and_no_row_persisted(
        self, conn: sqlite3.Connection, missing_key: str
    ) -> None:
        limits = dict(_LIMITS)
        del limits[missing_key]

        with pytest.raises(MissingLimitsError):
            _make_campaign(conn, campaign_id="camp_missing", limits=limits)

        count = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
        assert count == 0

    @pytest.mark.parametrize("zero_key", sorted(_LIMITS))
    def test_non_positive_limit_value_raises_and_no_row_persisted(
        self, conn: sqlite3.Connection, zero_key: str
    ) -> None:
        limits = dict(_LIMITS)
        limits[zero_key] = 0

        with pytest.raises(MissingLimitsError):
            _make_campaign(conn, campaign_id="camp_zero", limits=limits)

        count = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
        assert count == 0

    # `10**400` is a finite int but too large to convert to a float: it must
    # fail closed as a typed MissingLimitsError, not escape as an untyped
    # OverflowError from `math.isfinite()` (scoped re-judgment R3, A2 residual).
    @pytest.mark.parametrize("value", [float("inf"), float("nan"), 10**400])
    def test_non_finite_limit_value_raises_and_no_row_persisted(
        self, conn: sqlite3.Connection, value: float
    ) -> None:
        limits = dict(_LIMITS)
        limits["max_campaign_runtime_seconds"] = value

        with pytest.raises(MissingLimitsError):
            _make_campaign(conn, campaign_id="camp_non_finite", limits=limits)

        count = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
        assert count == 0

    def test_fractional_integer_limit_raises_and_no_row_persisted(
        self, conn: sqlite3.Connection
    ) -> None:
        limits = dict(_LIMITS)
        limits["max_candidates"] = 2.9

        with pytest.raises(MissingLimitsError):
            _make_campaign(conn, campaign_id="camp_fractional", limits=limits)

        count = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
        assert count == 0

    def test_large_whole_number_int_above_2_pow_53_is_accepted(
        self, conn: sqlite3.Connection
    ) -> None:
        """Precision regression (scoped re-judgment R2-2): a genuinely
        integral `int` count limit above `2**53` must NOT be
        false-rejected as "fractional" by `_validate_limits()`."""
        large = 2**53 + 1
        limits = dict(_LIMITS)
        limits["max_candidates"] = large

        campaign = _make_campaign(conn, campaign_id="camp_large_int", limits=limits)

        assert campaign.limits["max_candidates"] == large


class TestInvalidCampaignWindowRejected:
    """Judgment Day Phase-9 audit round 2, item CF7: `CampaignRepository
    .create()` now validates `train_start_utc`/`train_end_utc`/
    `oos_start_utc`/`oos_end_utc` BEFORE any INSERT --
    `InvalidCampaignWindowError`, no row persisted, on an inverted/
    degenerate window or a non-UTC-offset/unparseable timestamp. The
    adjacent shape (`train_end_utc == oos_start_utc`) remains explicitly
    allowed. Item RC7 extends the same BEFORE-INSERT validation to
    `validation_start_utc`/`validation_end_utc` — see
    `TestInvalidValidationWindowRejected` below."""

    def test_oos_end_at_or_before_oos_start_raises_and_no_row_persisted(
        self, conn: sqlite3.Connection
    ) -> None:
        with pytest.raises(InvalidCampaignWindowError):
            CampaignRepository(conn).create(
                campaign_id="camp_inverted_oos",
                spec_json="{}",
                limits=_LIMITS,
                train_start_utc="2020-01-01T00:00:00Z",
                train_end_utc="2020-06-01T00:00:00Z",
                validation_start_utc="2020-06-01T00:00:00Z",
                validation_end_utc="2020-06-01T00:00:00Z",
                oos_start_utc="2020-06-01T00:00:00Z",
                oos_end_utc="2020-06-01T00:00:00Z",  # == oos_start; must be strictly after
                created_at_utc="2020-01-01T00:00:00Z",
            )

        count = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
        assert count == 0

    def test_oos_start_before_train_end_raises_and_no_row_persisted(
        self, conn: sqlite3.Connection
    ) -> None:
        with pytest.raises(InvalidCampaignWindowError):
            CampaignRepository(conn).create(
                campaign_id="camp_inverted_train_end",
                spec_json="{}",
                limits=_LIMITS,
                train_start_utc="2020-01-01T00:00:00Z",
                train_end_utc="2020-06-01T00:00:00Z",
                validation_start_utc="2020-01-01T00:00:00Z",
                validation_end_utc="2020-06-01T00:00:00Z",
                oos_start_utc="2020-05-01T00:00:00Z",  # BEFORE train_end
                oos_end_utc="2021-01-01T00:00:00Z",
                created_at_utc="2020-01-01T00:00:00Z",
            )

        count = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
        assert count == 0

    def test_non_utc_offset_raises_and_no_row_persisted(self, conn: sqlite3.Connection) -> None:
        with pytest.raises(InvalidCampaignWindowError):
            CampaignRepository(conn).create(
                campaign_id="camp_non_utc",
                spec_json="{}",
                limits=_LIMITS,
                train_start_utc="2020-01-01T00:00:00+05:00",
                train_end_utc="2020-06-01T00:00:00Z",
                validation_start_utc="2020-01-01T00:00:00Z",
                validation_end_utc="2020-06-01T00:00:00Z",
                oos_start_utc="2020-06-01T00:00:00Z",
                oos_end_utc="2021-01-01T00:00:00Z",
                created_at_utc="2020-01-01T00:00:00Z",
            )

        count = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
        assert count == 0

    def test_unparseable_date_raises_and_no_row_persisted(
        self, conn: sqlite3.Connection
    ) -> None:
        with pytest.raises(InvalidCampaignWindowError):
            CampaignRepository(conn).create(
                campaign_id="camp_unparseable",
                spec_json="{}",
                limits=_LIMITS,
                train_start_utc="not-a-valid-date",
                train_end_utc="2020-06-01T00:00:00Z",
                validation_start_utc="2020-01-01T00:00:00Z",
                validation_end_utc="2020-06-01T00:00:00Z",
                oos_start_utc="2020-06-01T00:00:00Z",
                oos_end_utc="2021-01-01T00:00:00Z",
                created_at_utc="2020-01-01T00:00:00Z",
            )

        count = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
        assert count == 0

    def test_adjacent_train_end_equals_oos_start_is_accepted(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = CampaignRepository(conn).create(
            campaign_id="camp_adjacent_ok",
            spec_json="{}",
            limits=_LIMITS,
            train_start_utc="2020-01-01T00:00:00Z",
            train_end_utc="2020-06-30T00:00:00Z",
            validation_start_utc="2020-01-01T00:00:00Z",
            validation_end_utc="2020-06-30T00:00:00Z",
            oos_start_utc="2020-06-30T00:00:00Z",  # == train_end; explicitly allowed
            oos_end_utc="2021-01-01T00:00:00Z",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        assert campaign.oos_start_utc == campaign.train_end_utc


class TestInvalidValidationWindowRejected:
    """Judgment Day Phase-9 audit round 2, item RC7: CF7's
    `_validate_window()` validated only train/OOS bounds --
    `validation_start_utc`/`validation_end_utc` were persisted
    unvalidated. `CampaignRepository.create()` now also requires
    `train_start_utc <= validation_start_utc <= validation_end_utc <=
    oos_start_utc` BEFORE any INSERT -- `InvalidCampaignWindowError`, no
    row persisted, otherwise. A degenerate (zero-length)
    `validation_start_utc == validation_end_utc` window is explicitly
    allowed."""

    def test_validation_end_before_validation_start_raises_and_no_row_persisted(
        self, conn: sqlite3.Connection
    ) -> None:
        with pytest.raises(InvalidCampaignWindowError):
            CampaignRepository(conn).create(
                campaign_id="camp_inverted_validation",
                spec_json="{}",
                limits=_LIMITS,
                train_start_utc="2020-01-01T00:00:00Z",
                train_end_utc="2020-06-01T00:00:00Z",
                validation_start_utc="2020-06-01T00:00:00Z",
                validation_end_utc="2020-01-01T00:00:00Z",  # BEFORE validation_start
                oos_start_utc="2020-06-01T00:00:00Z",
                oos_end_utc="2021-01-01T00:00:00Z",
                created_at_utc="2020-01-01T00:00:00Z",
            )

        count = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
        assert count == 0

    def test_validation_start_before_train_start_raises_and_no_row_persisted(
        self, conn: sqlite3.Connection
    ) -> None:
        with pytest.raises(InvalidCampaignWindowError):
            CampaignRepository(conn).create(
                campaign_id="camp_validation_before_train",
                spec_json="{}",
                limits=_LIMITS,
                train_start_utc="2020-01-01T00:00:00Z",
                train_end_utc="2020-06-01T00:00:00Z",
                validation_start_utc="2019-01-01T00:00:00Z",  # BEFORE train_start
                validation_end_utc="2020-06-01T00:00:00Z",
                oos_start_utc="2020-06-01T00:00:00Z",
                oos_end_utc="2021-01-01T00:00:00Z",
                created_at_utc="2020-01-01T00:00:00Z",
            )

        count = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
        assert count == 0

    def test_validation_end_after_oos_start_raises_and_no_row_persisted(
        self, conn: sqlite3.Connection
    ) -> None:
        with pytest.raises(InvalidCampaignWindowError):
            CampaignRepository(conn).create(
                campaign_id="camp_validation_after_oos_start",
                spec_json="{}",
                limits=_LIMITS,
                train_start_utc="2020-01-01T00:00:00Z",
                train_end_utc="2020-06-01T00:00:00Z",
                validation_start_utc="2020-06-01T00:00:00Z",
                validation_end_utc="2020-07-01T00:00:00Z",  # AFTER oos_start
                oos_start_utc="2020-06-30T00:00:00Z",
                oos_end_utc="2021-01-01T00:00:00Z",
                created_at_utc="2020-01-01T00:00:00Z",
            )

        count = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
        assert count == 0

    def test_degenerate_zero_length_validation_window_is_accepted(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = CampaignRepository(conn).create(
            campaign_id="camp_degenerate_validation_ok",
            spec_json="{}",
            limits=_LIMITS,
            train_start_utc="2020-01-01T00:00:00Z",
            train_end_utc="2020-06-01T00:00:00Z",
            validation_start_utc="2020-06-01T00:00:00Z",
            validation_end_utc="2020-06-01T00:00:00Z",  # == validation_start; allowed
            oos_start_utc="2020-06-01T00:00:00Z",
            oos_end_utc="2021-01-01T00:00:00Z",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        assert campaign.validation_start_utc == campaign.validation_end_utc


class TestOOSLockRestartProof:
    """Spec `oos-write-once-lock`, scenario "process restart between
    optimization and OOS evaluation -> repository reads oos_results
    presence from DB" (task 2.3) — lock is DERIVED from row existence,
    never a cached/in-memory flag."""

    def test_lock_status_derived_from_row_existence_survives_reconnect(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "restart_proof.sqlite3"
        conn1 = db.connect(db_path)
        campaign = _make_campaign(conn1, campaign_id="camp_restart")
        candidate = _make_candidate(conn1, campaign.id, candidate_id="cand_restart")
        _optimize(conn1, candidate.id)
        conn1.commit()
        OOSResultRepository(conn1)._record(
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            backtest_id=None,
            passed=True,
            metrics_json="{}",
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        conn1.close()

        conn2 = db.connect(db_path)  # fresh connection/process — no shared state with conn1

        assert OOSResultRepository(conn2).locked(campaign.id) is True

    def test_lock_status_false_when_no_oos_result_recorded(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_unlocked")

        assert OOSResultRepository(conn).locked(campaign.id) is False


class TestRepositoryRefusalLayer:
    """Design decision "Enforcement depth: 4 layers" — repository refusal
    (typed errors) on top of the raw DB triggers/constraints proven above."""

    def test_oos_result_repository_refuses_second_record_for_same_campaign(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_repo_refuse")
        candidate1 = _make_candidate(conn, campaign.id, candidate_id="cand_repo_1")
        candidate2 = _make_candidate(conn, campaign.id, candidate_id="cand_repo_2")
        _optimize(conn, candidate1.id)
        conn.commit()
        repo = OOSResultRepository(conn)
        repo._record(
            campaign_id=campaign.id,
            candidate_id=candidate1.id,
            backtest_id=None,
            passed=True,
            metrics_json="{}",
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

        with pytest.raises(OOSWriteOnceViolationError):
            repo._record(
                campaign_id=campaign.id,
                candidate_id=candidate2.id,
                backtest_id=None,
                passed=False,
                metrics_json="{}",
                recorded_at_utc="2020-01-02T00:00:00Z",
            )

    def test_candidate_repository_refuses_create_after_campaign_oos(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_repo_block")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_repo_block_1")
        _optimize(conn, candidate.id)
        conn.commit()
        OOSResultRepository(conn)._record(
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            backtest_id=None,
            passed=True,
            metrics_json="{}",
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

        with pytest.raises(OOSWriteOnceViolationError):
            CandidateRepository(conn).create(
                campaign_id=campaign.id,
                candidate_id="cand_repo_block_2",
                state="IDEA",
                params_json="{}",
                generation=1,
                parameter_count=5,
                complexity_score=1.0,
                created_at_utc="2020-01-01T00:00:00Z",
            )


class TestOOSOutcomeStructurallyBoundToState:
    """Judgment Day CONFIRMED CRITICAL (both judges): the OOS outcome must
    be bound to `candidates.state` at the DB layer, not merely by app-layer
    discipline — a raw `UPDATE candidates SET state='OUT_OF_SAMPLE_PASSED'`
    must be structurally impossible unless a `passed=1` `oos_results` row
    already exists for that candidate (migration 002,
    `candidates_oos_passed_requires_passed_result` trigger)."""

    def test_raw_update_to_oos_passed_without_any_oos_result_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_oos_bind_none")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_oos_bind_none")
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?",
                (candidate.id,),
            )

        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "IDEA"

    def test_raw_update_to_oos_passed_with_failed_oos_result_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_oos_bind_failed")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_oos_bind_failed")
        _optimize(conn, candidate.id)
        _insert_raw_oos_result(
            conn, campaign_id=campaign.id, candidate_id=candidate.id, passed=0
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?",
                (candidate.id,),
            )

        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        # Forced to OPTIMIZED (via `_optimize()`) before the failed-result
        # insert, per migration 003's INSERT-side requirement -- the
        # rejected UPDATE above never took effect, so it stays OPTIMIZED,
        # not IDEA.
        assert row[0] == "OPTIMIZED"

    def test_raw_update_to_oos_passed_with_passed_oos_result_succeeds(
        self, conn: sqlite3.Connection
    ) -> None:
        """Confirms the trigger does not block the legitimate case: once a
        `passed=1` row exists for the candidate, the state UPDATE is
        allowed (this is exactly what `service.record_oos_result()` does,
        in the same transaction, one statement later)."""
        campaign = _make_campaign(conn, campaign_id="camp_oos_bind_ok")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_oos_bind_ok")
        _optimize(conn, candidate.id)
        _insert_raw_oos_result(
            conn, campaign_id=campaign.id, candidate_id=candidate.id, passed=1
        )

        conn.execute(
            "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?",
            (candidate.id,),
        )
        conn.commit()

        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "OUT_OF_SAMPLE_PASSED"


class TestCampaignRejectedIsTerminalAtDBLayer:
    """Judgment Day CONFIRMED CRITICAL (both judges): a `CAMPAIGN_REJECTED`
    campaign must be structurally unreopenable — a raw
    `UPDATE campaigns SET state=...` moving it OUT of `CAMPAIGN_REJECTED`
    must be rejected at the DB layer (migration 002,
    `campaigns_no_reopen_after_rejected` trigger)."""

    def test_raw_update_out_of_campaign_rejected_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_reject_terminal")
        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE campaigns SET state = 'ACTIVE' WHERE id = ?", (campaign.id,)
            )

        row = conn.execute(
            "SELECT state FROM campaigns WHERE id = ?", (campaign.id,)
        ).fetchone()
        assert row[0] == "CAMPAIGN_REJECTED"

    def test_raw_update_within_campaign_rejected_still_allowed(
        self, conn: sqlite3.Connection
    ) -> None:
        """A no-op-ish UPDATE that keeps `state = 'CAMPAIGN_REJECTED'` must
        not be blocked by the trigger (WHEN clause only fires when the
        state actually changes away from CAMPAIGN_REJECTED)."""
        campaign = _make_campaign(conn, campaign_id="camp_reject_noop")
        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()

        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()

        row = conn.execute(
            "SELECT state FROM campaigns WHERE id = ?", (campaign.id,)
        ).fetchone()
        assert row[0] == "CAMPAIGN_REJECTED"


class TestCandidateFreezeCoversAllNonStateColumns:
    """Judgment Day CONFIRMED CRITICAL (both judges): FIX 3 — the freeze
    trigger's WHEN clause was missing `optimization_passes` and
    `created_at_utc`; ALL non-state candidate columns must be immutable
    once the campaign OOS is recorded."""

    def test_optimization_passes_update_after_campaign_oos_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_freeze_passes")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_freeze_passes")
        _optimize(conn, candidate.id)
        _insert_raw_oos_result(conn, campaign_id=campaign.id, candidate_id=candidate.id)
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET optimization_passes = 999 WHERE id = ?",
                (candidate.id,),
            )

        row = conn.execute(
            "SELECT optimization_passes FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == 0

    def test_created_at_utc_update_after_campaign_oos_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_freeze_created")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_freeze_created")
        _optimize(conn, candidate.id)
        _insert_raw_oos_result(conn, campaign_id=campaign.id, candidate_id=candidate.id)
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET created_at_utc = '2099-01-01T00:00:00Z' WHERE id = ?",
                (candidate.id,),
            )

        row = conn.execute(
            "SELECT created_at_utc FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "2020-01-01T00:00:00Z"


class TestOOSResultRepositoryRecordIsNotPublicBypass:
    """Judgment Day CONFIRMED CRITICAL (both judges): FIX 2 —
    `OOSResultRepository.record()` was a public bypass allowing an
    `oos_results` row to be inserted (and committed) outside of
    `rtb.campaign.service.record_oos_result()`'s single guarded
    transaction. It is now internalized (`_record`) and no longer part of
    `rtb.storage`'s public `__all__` export surface."""

    def test_oos_result_repository_not_in_storage_all(self) -> None:
        import rtb.storage as storage_pkg

        assert "OOSResultRepository" not in storage_pkg.__all__

    def test_record_method_no_longer_exists_on_oos_result_repository(self) -> None:
        assert not hasattr(OOSResultRepository, "record")

    def test_internal_record_primitive_still_refuses_second_write(
        self, conn: sqlite3.Connection
    ) -> None:
        """The internalized primitive still enforces write-once refusal —
        FIX 2 removes the PUBLIC bypass, it does not remove the guard."""
        campaign = _make_campaign(conn, campaign_id="camp_internal_record")
        candidate1 = _make_candidate(conn, campaign.id, candidate_id="cand_internal_1")
        candidate2 = _make_candidate(conn, campaign.id, candidate_id="cand_internal_2")
        _optimize(conn, candidate1.id)
        conn.commit()
        repo = OOSResultRepository(conn)
        repo._record(
            campaign_id=campaign.id,
            candidate_id=candidate1.id,
            backtest_id=None,
            passed=True,
            metrics_json="{}",
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

        with pytest.raises(OOSWriteOnceViolationError):
            repo._record(
                campaign_id=campaign.id,
                candidate_id=candidate2.id,
                backtest_id=None,
                passed=False,
                metrics_json="{}",
                recorded_at_utc="2020-01-02T00:00:00Z",
            )


class TestCandidateInsertMustBeInitialState:
    """Judgment Day ROUND-2 CONFIRMED (both judges): the round-1
    state-binding triggers were UPDATE-only, so INSERT-based paths still
    fabricated a passed/reopened state -- FIX 1 closes raw INSERT (and,
    since `INSERT OR REPLACE` is DELETE+INSERT under the hood, closes
    that path too) via a BEFORE INSERT trigger requiring
    `NEW.state = 'IDEA'` (the only legitimate initial candidate state --
    `CandidateRepository.create()`'s default)."""

    def test_raw_insert_with_non_initial_state_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_insert_fab")
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO candidates (campaign_id, candidate_id, state, params_json, "
                "generation, optimization_passes, parameter_count, complexity_score, "
                "created_at_utc) VALUES (?, 'cand_insert_fab', 'OUT_OF_SAMPLE_PASSED', "
                "'{}', 1, 0, 5, 1.0, '2020-01-01T00:00:00Z')",
                (campaign.id,),
            )

        count = conn.execute(
            "SELECT COUNT(*) FROM candidates WHERE campaign_id = ?", (campaign.id,)
        ).fetchone()[0]
        assert count == 0

    def test_raw_insert_with_initial_state_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_insert_ok")
        conn.commit()

        conn.execute(
            "INSERT INTO candidates (campaign_id, candidate_id, state, params_json, "
            "generation, optimization_passes, parameter_count, complexity_score, "
            "created_at_utc) VALUES (?, 'cand_insert_ok', 'IDEA', "
            "'{}', 1, 0, 5, 1.0, '2020-01-01T00:00:00Z')",
            (campaign.id,),
        )
        conn.commit()

        row = conn.execute(
            "SELECT state FROM candidates WHERE candidate_id = 'cand_insert_ok'"
        ).fetchone()
        assert row[0] == "IDEA"

    def test_insert_or_replace_re_inserting_existing_candidate_with_non_initial_state_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        """`INSERT OR REPLACE` against an existing PK is DELETE+INSERT,
        both halves inside the SAME SQL statement -- the re-INSERT half
        hits the BEFORE INSERT trigger, which backs out the WHOLE
        statement (including its own DELETE half, per SQLite's
        `RAISE(ABORT, ...)` semantics), leaving the original row
        untouched."""
        campaign = _make_campaign(conn, campaign_id="camp_replace_fab")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_replace_fab")
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT OR REPLACE INTO candidates (id, campaign_id, candidate_id, state, "
                "params_json, generation, optimization_passes, parameter_count, "
                "complexity_score, created_at_utc) VALUES (?, ?, 'cand_replace_fab', "
                "'OUT_OF_SAMPLE_PASSED', '{}', 1, 0, 5, 1.0, '2020-01-01T00:00:00Z')",
                (candidate.id, campaign.id),
            )

        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row is not None
        assert row[0] == "IDEA"


class TestCandidateRepositoryCreateRejectsNonInitialState:
    """Judgment Day ROUND-2 CONFIRMED (both judges): FIX 2 --
    repository-layer defense in depth, a clear typed error BEFORE the
    FIX 1 trigger ever fires (mirrors design decision "Enforcement
    depth: 4 layers")."""

    @pytest.mark.parametrize(
        "state",
        [
            "GENERATED",
            "COMPILED",
            "SMOKE_TEST_PASSED",
            "BACKTESTED",
            "OPTIMIZED",
            "OUT_OF_SAMPLE_PASSED",
            "WALK_FORWARD_PASSED",
            "SENSITIVITY_PASSED",
            "MONTE_CARLO_PASSED",
            "APPROVED_FOR_DEMO",
            "CANDIDATE_REJECTED",
        ],
    )
    def test_create_with_non_initial_state_raises_and_no_row_persisted(
        self, conn: sqlite3.Connection, state: str
    ) -> None:
        campaign = _make_campaign(conn, campaign_id=f"camp_create_bad_{state}")

        with pytest.raises(InvalidCandidateStateError):
            CandidateRepository(conn).create(
                campaign_id=campaign.id,
                candidate_id=f"cand_create_bad_{state}",
                state=state,
                params_json="{}",
                generation=1,
                parameter_count=5,
                complexity_score=1.0,
                created_at_utc="2020-01-01T00:00:00Z",
            )

        count = conn.execute(
            "SELECT COUNT(*) FROM candidates WHERE campaign_id = ?", (campaign.id,)
        ).fetchone()[0]
        assert count == 0

    def test_create_with_initial_state_still_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_create_ok")

        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_create_ok",
            state="IDEA",
            params_json="{}",
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
        )

        assert candidate.state == "IDEA"


class TestCampaignRejectedCannotBeDeleted:
    """Judgment Day ROUND-2 CONFIRMED (both judges): FIX 3 -- a raw
    DELETE of a `CAMPAIGN_REJECTED` campaign row (the DELETE half of an
    `INSERT OR REPLACE` that would otherwise reopen it under the same
    PK) must be rejected at the DB layer."""

    def test_raw_delete_of_rejected_campaign_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_del_rejected")
        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM campaigns WHERE id = ?", (campaign.id,))

        row = conn.execute(
            "SELECT state FROM campaigns WHERE id = ?", (campaign.id,)
        ).fetchone()
        assert row is not None
        assert row[0] == "CAMPAIGN_REJECTED"

    def test_insert_or_replace_reopening_rejected_campaign_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        """`INSERT OR REPLACE` against the same campaign row id deletes
        the conflicting row first -- FIX 3's BEFORE DELETE trigger blocks
        that DELETE half, so the whole statement backs out and the
        rejected row survives untouched."""
        campaign = _make_campaign(conn, campaign_id="camp_replace_reopen")
        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT OR REPLACE INTO campaigns (id, campaign_id, spec_json, limits_json, "
                "train_start_utc, train_end_utc, validation_start_utc, validation_end_utc, "
                "oos_start_utc, oos_end_utc, state, created_at_utc) VALUES "
                "(?, 'camp_replace_reopen', '{}', ?, '2020-01-01T00:00:00Z', "
                "'2021-01-01T00:00:00Z', '2021-01-01T00:00:00Z', '2021-06-01T00:00:00Z', "
                "'2021-06-01T00:00:00Z', '2022-01-01T00:00:00Z', 'ACTIVE', "
                "'2020-01-01T00:00:00Z')",
                (campaign.id, json.dumps(_LIMITS)),
            )

        row = conn.execute(
            "SELECT state FROM campaigns WHERE id = ?", (campaign.id,)
        ).fetchone()
        assert row is not None
        assert row[0] == "CAMPAIGN_REJECTED"

    def test_active_campaign_row_delete_is_rejected(self, conn: sqlite3.Connection) -> None:
        """Migration 012 (JD R2 finding G1) made `campaigns` fully
        append-only: `campaigns_no_delete` is unconditional, not scoped to
        `CAMPAIGN_REJECTED`/`COMPLETED` -- an `ACTIVE` row is no longer
        deletable either. This subsumes migrations 002/011's conditional
        DELETE guards (`campaigns_no_delete_when_rejected`,
        `campaigns_no_delete_when_completed`), which stay in place,
        redundant but harmless (no legitimate code path deletes any
        campaign row either way; repositories are append-only/immutable
        by omission)."""
        campaign = _make_campaign(conn, campaign_id="camp_del_active")

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM campaigns WHERE id = ?", (campaign.id,))

        row = conn.execute(
            "SELECT id FROM campaigns WHERE id = ?", (campaign.id,)
        ).fetchone()
        assert row is not None


class TestOOSStateBindIsCampaignScopedAndCoversAllPostOOSStates:
    """Judgment Day ROUND-2 CONFIRMED (both judges): FIX 4 --
    `candidates_oos_passed_requires_passed_result` only checked
    `NEW.state = 'OUT_OF_SAMPLE_PASSED'` and only matched on
    `candidate_id` -- a raw UPDATE straight to a LATER post-OOS state
    skipped the check entirely (the "one state later" fabrication), and
    a cross-campaign `oos_results` row could satisfy it (the
    cross-campaign evidence fabrication). Both are closed."""

    def test_cross_campaign_oos_result_does_not_satisfy_the_bind(
        self, conn: sqlite3.Connection
    ) -> None:
        """Change `phase-4b-resilience-hardening` (WU-4) migration 003
        closes this fabrication one layer EARLIER than this test
        originally proved: the cross-campaign `oos_results` INSERT
        itself is now rejected (candidate does not belong to
        `other_campaign`), so the row this test used to seed via raw SQL
        can no longer be constructed at all -- the subsequent
        `candidates_oos_passed_requires_passed_result` UPDATE-bind check
        this test originally exercised is now unreachable via this raw
        path, which is exactly the point: defense in depth, one layer
        deeper."""
        other_campaign = _make_campaign(conn, campaign_id="camp_oos_cross_other")
        victim_campaign = _make_campaign(conn, campaign_id="camp_oos_cross_victim")
        victim = _make_candidate(conn, victim_campaign.id, candidate_id="cand_oos_cross_victim")
        _optimize(conn, victim.id)
        conn.commit()

        # passed=1 evidence recorded against a DIFFERENT campaign than
        # the victim's own -- migration 003 rejects the INSERT itself.
        with pytest.raises(sqlite3.IntegrityError):
            _insert_raw_oos_result(
                conn, campaign_id=other_campaign.id, candidate_id=victim.id, passed=1
            )

        count = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
        assert count == 0
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (victim.id,)
        ).fetchone()
        assert row[0] == "OPTIMIZED"

    @pytest.mark.parametrize(
        "state",
        ["WALK_FORWARD_PASSED", "SENSITIVITY_PASSED", "MONTE_CARLO_PASSED", "APPROVED_FOR_DEMO"],
    )
    def test_raw_update_directly_to_a_later_post_oos_state_without_evidence_is_rejected(
        self, conn: sqlite3.Connection, state: str
    ) -> None:
        campaign = _make_campaign(conn, campaign_id=f"camp_oos_skip_{state}")
        candidate = _make_candidate(conn, campaign.id, candidate_id=f"cand_oos_skip_{state}")
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE candidates SET state = ? WHERE id = ?", (state, candidate.id))

        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "IDEA"

    def test_same_campaign_passed_result_allows_a_later_post_oos_state_directly(
        self, conn: sqlite3.Connection
    ) -> None:
        """Once same-campaign passed=1 evidence exists for the
        candidate, any post-OOS state UP TO AND INCLUDING
        `MONTE_CARLO_PASSED` is reachable directly -- mirrors the
        legitimate chain (`record_oos_result()` inserting the row, then
        each robustness gate advancing WALK_FORWARD_PASSED -> ... ->
        MONTE_CARLO_PASSED, all validated against that SAME `oos_results`
        row and, since migration 008 (change
        `state-machine-structural-hardening`), against each state's own
        `passed=1` evidence row too).

        Correctly-staged raw staircase (change
        `state-machine-structural-hardening`): migration 008's INSERT-
        origin triggers on `walk_forward_results`/`sensitivity_results`/
        `monte_carlo_results` require the candidate to be in each table's
        own exact prior state AT INSERT TIME, and migration 008's
        UPDATE-side evidence triggers require the matching `passed=1`
        row to already exist before the candidate reaches each PASSED
        state -- so each evidence row is inserted, THEN the candidate is
        advanced one rung, mirroring the real gates' own insert-before-
        update ordering exactly; a raw jump straight to
        `MONTE_CARLO_PASSED` with only `oos_results` seeded is no longer
        constructible after migration 008.

        `APPROVED_FOR_DEMO` is deliberately EXCLUDED from this raw-UPDATE
        proof (change `phase-6-approved-package-freezing`): that ONE
        further edge additionally requires an `approved_packages` row
        (migration 007's `candidates_approved_for_demo_requires_package`
        structural lock) -- see `test_storage_schema_migration_007.py`'s
        `TestStructuralLock` for that dedicated coverage."""
        campaign = _make_campaign(conn, campaign_id="camp_oos_direct_ok")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_oos_direct_ok")
        _optimize(conn, candidate.id)
        _insert_raw_oos_result(conn, campaign_id=campaign.id, candidate_id=candidate.id, passed=1)
        conn.execute(
            "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?", (candidate.id,)
        )

        _insert_raw_walk_forward_result(conn, candidate_id=candidate.id, passed=1)
        conn.execute(
            "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?", (candidate.id,)
        )

        _insert_raw_sensitivity_result(conn, candidate_id=candidate.id, passed=1)
        conn.execute(
            "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?", (candidate.id,)
        )

        _insert_raw_monte_carlo_result(conn, candidate_id=candidate.id, passed=1)
        conn.execute(
            "UPDATE candidates SET state = 'MONTE_CARLO_PASSED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()

        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "MONTE_CARLO_PASSED"


class TestCandidateRepositoryCountCandidatesForCampaign:
    """`CandidateRepository.count_candidates_for_campaign()` (change
    `campaign-usage-computation`): a persisted-row COUNT, keyed on the
    campaign's INTEGER row id, never the public text `campaign_id`, and
    never materializing full rows the way `list_candidates_for_campaign`
    does."""

    def test_keys_on_row_id_and_distinguishes_two_campaigns(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign_a = _make_campaign(conn, campaign_id="camp_count_a")
        campaign_b = _make_campaign(conn, campaign_id="camp_count_b")
        _make_candidate(conn, campaign_a.id, candidate_id="cand_count_a1")
        _make_candidate(conn, campaign_a.id, candidate_id="cand_count_a2")
        _make_candidate(conn, campaign_a.id, candidate_id="cand_count_a3")
        _make_candidate(conn, campaign_b.id, candidate_id="cand_count_b1")

        repo = CandidateRepository(conn)
        assert repo.count_candidates_for_campaign(campaign_a.id) == 3
        assert repo.count_candidates_for_campaign(campaign_b.id) == 1
        # Keys on the row id, never the public text `campaign_id`: the two
        # campaigns' row ids are guaranteed distinct even though neither
        # equals either campaign's own `campaign_id` text.
        assert campaign_a.id != campaign_b.id

    def test_returns_zero_for_a_campaign_with_no_candidates(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_count_empty")
        assert CandidateRepository(conn).count_candidates_for_campaign(campaign.id) == 0


class TestCampaignRepositoryGetByRowId:
    """`CampaignRepository.get_by_row_id()` (design D1, change
    `system-a-driver-cli`): reads by the INTERNAL integer row id, the
    same key `Candidate.campaign_id` carries -- never the public
    `campaign_id` text `get()` uses."""

    def test_found_returns_the_same_campaign_get_returns(self, conn: sqlite3.Connection) -> None:
        created = _make_campaign(conn, campaign_id="camp_row_id_found")

        fetched = CampaignRepository(conn).get_by_row_id(created.id)

        assert fetched == created
        assert fetched == CampaignRepository(conn).get("camp_row_id_found")

    def test_unknown_row_id_raises_key_error(self, conn: sqlite3.Connection) -> None:
        with pytest.raises(KeyError):
            CampaignRepository(conn).get_by_row_id(2_147_483_647)
