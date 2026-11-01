"""Tests for `rtb.storage.attempt_memory`.

The class that matters most here is `TestTheResultTablesAreStructurally
Unreachable`. Everything else checks that the module reports the right
coverage; that class checks it CANNOT report a measurement, by scanning
the module's own source for the names of every table that holds one.

That is the same technique `test_permissions.py` uses to pin the trade
safety invariant (`order_send` and friends appear nowhere under
`backend/src/rtb`), and it is here for the same reason: a guarantee that
rests on the current author having read a docstring is not a guarantee.
"""

from __future__ import annotations

import ast
import json
import sqlite3
from pathlib import Path

import pytest

from rtb.campaign.states import CandidateState
from rtb.storage import schema
from rtb.storage.attempt_memory import (
    _CANDIDATE_STATES,
    _KNOWN_FAILURE_STAGES,
    _KNOWN_STAGE_TOKENS,
    _POST_OPTIMIZATION_STAGE_TOKENS,
    _POST_OPTIMIZATION_STATES,
    _TERMINAL_CANDIDATE_STATES,
    SATURATION_ATTEMPT_FLOOR,
    AttemptMemoryRepository,
    DeclaredAxis,
    FamilyMemory,
    PriorAttempt,
    _classify_stage,
)
from rtb.storage.db import connect

FINGERPRINT = "a" * 64
OTHER_FINGERPRINT = "b" * 64

_LIMITS = json.dumps(
    {
        "max_candidates": 50,
        "max_generations": 10,
        "max_optimization_passes": 5,
        "max_campaign_runtime_seconds": 100000.0,
        "max_parameter_count": 20,
        "max_strategy_complexity_score": 100.0,
    }
)


def _campaign(conn: sqlite3.Connection, campaign_id: str) -> int:
    conn.execute(
        "INSERT INTO campaigns (campaign_id, spec_json, limits_json, train_start_utc, "
        " train_end_utc, validation_start_utc, validation_end_utc, oos_start_utc, "
        " oos_end_utc, state, created_at_utc) "
        "VALUES (?, '{}', ?, '2024-01-01T00:00:00Z', '2025-01-01T00:00:00Z', "
        "'2025-01-01T00:00:00Z', '2025-06-01T00:00:00Z', '2025-06-01T00:00:00Z', "
        "'2026-01-01T00:00:00Z', 'ACTIVE', '2026-08-05T00:00:00Z')",
        (campaign_id, _LIMITS),
    )
    row = conn.execute(
        "SELECT id FROM campaigns WHERE campaign_id = ?", (campaign_id,)
    ).fetchone()
    return int(row[0])


def _candidate(conn: sqlite3.Connection, campaign_row: int, candidate_id: str, params: dict) -> int:
    conn.execute(
        "INSERT INTO candidates (campaign_id, candidate_id, state, params_json, generation, "
        " optimization_passes, parameter_count, complexity_score, created_at_utc) "
        "VALUES (?, ?, 'IDEA', ?, 1, 0, 2, 1.0, '2026-08-05T00:00:00Z')",
        (campaign_row, candidate_id, json.dumps(params)),
    )
    return int(
        conn.execute(
            "SELECT id FROM candidates WHERE candidate_id = ?", (candidate_id,)
        ).fetchone()[0]
    )


def _design(
    conn: sqlite3.Connection,
    campaign_row: int,
    design_id: str,
    fingerprint: str | None,
    *,
    created_at: str = "2026-08-05T00:00:00Z",
) -> None:
    conn.execute(
        "INSERT INTO strategy_designs (design_id, campaign_id, design_json, status, "
        " created_at_utc, fingerprint) VALUES (?, ?, '{}', 'DRAFTED', ?, ?)",
        (design_id, campaign_row, created_at, fingerprint),
    )


def _mint(conn: sqlite3.Connection, design_id: str, candidate_row: int) -> None:
    conn.execute("UPDATE candidates SET state='GENERATED' WHERE id=?", (candidate_row,))
    conn.execute(
        "UPDATE strategy_designs SET status='GENERATED', candidate_id=?, code_sha256=?, "
        " finalized_at_utc='2026-08-05T02:00:00Z' WHERE design_id=?",
        (candidate_row, "c" * 64, design_id),
    )


def _optimize(conn: sqlite3.Connection, candidate_row: int, best_params: dict) -> None:
    """Drive a candidate to `OPTIMIZED` the way `rtb.campaign.
    optimization_gate` does -- including the `params_json` OVERWRITE that
    replaces the mint-time values with the optimizer's selected cell.

    Both writes are needed and both are the point. The schema refuses
    `OPTIMIZED` without a `passed=1 optimization_results` row
    (`candidates_optimized_requires_passed_result`), so a test that skipped
    the evidence row could not reach the state where the leak existed --
    which is exactly why the original fixture, stopping at `GENERATED`,
    let the defect through."""
    best_params_json = json.dumps(best_params)
    for state in ("COMPILED", "SMOKE_TEST_PASSED", "BACKTESTED"):
        conn.execute("UPDATE candidates SET state=? WHERE id=?", (state, candidate_row))
    conn.execute(
        "INSERT INTO optimization_results (candidate_id, pass_number, base_params_json, "
        " grid_points_json, grid_metrics_json, scores_json, objective_name, best_index, "
        " best_params_json, best_score, evaluation_from_utc, evaluation_to_utc, passed, "
        " recorded_at_utc) "
        "VALUES (?, 1, '{}', '[]', '[]', '[]', 'net_profit', 0, ?, 1.0, "
        "'2024-01-01T00:00:00Z', '2025-01-01T00:00:00Z', 1, '2026-08-05T04:00:00Z')",
        (candidate_row, best_params_json),
    )
    conn.execute(
        "UPDATE candidates SET state='OPTIMIZED', optimization_passes=1, params_json=? "
        "WHERE id=?",
        (best_params_json, candidate_row),
    )


def _robustness_config(conn: sqlite3.Connection, campaign_row: int, axes: list[dict]) -> None:
    conn.execute(
        "INSERT INTO campaign_robustness_configs (campaign_id, walk_forward_json, "
        " sensitivity_json, monte_carlo_json, optimization_json, recorded_at_utc) "
        "VALUES (?, '{}', '{}', '{}', ?, '2026-08-05T00:00:00Z')",
        (campaign_row, json.dumps({"axes": axes, "max_grid_points": 100})),
    )


def _reject(
    conn: sqlite3.Connection,
    campaign_row: int,
    candidate_row: int,
    from_state: str,
    reason: str,
) -> None:
    conn.execute("UPDATE candidates SET state='CANDIDATE_REJECTED' WHERE id=?", (candidate_row,))
    conn.execute(
        "INSERT INTO transition_log (campaign_id, candidate_id, from_state, to_state, "
        " reason, occurred_at_utc) VALUES (?, ?, ?, 'CANDIDATE_REJECTED', ?, "
        "'2026-08-05T03:00:00Z')",
        (campaign_row, candidate_row, from_state, reason),
    )


def _all_schema_tables() -> tuple[str, ...]:
    conn = sqlite3.connect(":memory:")
    try:
        schema.apply_migrations(conn)
        return tuple(
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        )
    finally:
        conn.close()


_ALL_SCHEMA_TABLES = _all_schema_tables()

"""Every table `rtb.storage.schema` creates, so the positive-half
assertion below can name what this module reads instead of only what it
must not. Pinned against the live schema by
`test_the_table_inventory_is_complete`."""

_QUERY_BEARING_SAMPLE = 'x = conn.execute("SELECT 1 FROM oos_results")'
"""A line that genuinely reads the holdout table, used to prove the
scanner below can still see one."""


def _attempt(design_id: str, *, state: str | None) -> PriorAttempt:
    """A `PriorAttempt` for the property tests that do not need SQLite."""
    return PriorAttempt(
        design_id=design_id,
        campaign_id="20260805-eurusd-d1-macd-001",
        campaign_train_start_utc="2024-01-01T00:00:00Z",
        campaign_train_end_utc="2025-01-01T00:00:00Z",
        generation_outcome="GENERATED" if state else "DRAFTED",
        failure_stage=None,
        candidate_id=f"{design_id}-c001" if state else None,
        candidate_state=state,
        rejected_from_state=None,
        rejected_at_stage=None,
        optimization_passes=0,
        recorded_at="2026-08-05T00:00:00Z",
        declared_axes=(),
    )


def _module_source() -> str:
    from rtb.storage import attempt_memory

    return Path(attempt_memory.__file__).read_text(encoding="utf-8")


def _executable_source(source: str) -> str:
    """`source` with every comment and string literal removed.

    SQL in this codebase lives in string literals, so stripping them
    would blind the scan -- except that these particular literals are
    the only place a table name could appear as CODE, and a docstring is
    the only place it appears as PROSE. The distinction that actually
    works is therefore not string-vs-code but DOCSTRING-vs-other-string:
    docstrings are the statement-position strings `ast` exposes through
    `ast.get_docstring()`, and everything else is executable.

    So: parse, blank every STATEMENT-POSITION string constant, unparse.
    Comments vanish with the parse. That covers ordinary docstrings and
    the attribute docstrings this module uses under its module-level
    constants -- which the first draft of this helper missed, because
    they are not `body[0]` of anything. A bare string in statement
    position is never executable code, so blanking all of them is both
    safe and the complete rule.

    What remains is code plus the string literals that are part of an
    expression -- exactly the surface where a query can hide."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            node.value.value = ""
    return ast.unparse(tree)


@pytest.fixture
def conn(tmp_path: Path):
    connection = connect(tmp_path / "memory.db")
    yield connection
    connection.close()


class TestTheResultTablesAreStructurallyUnreachable:
    """The guarantee, pinned by scanning this module's own source.

    A memory that returns COVERAGE biases nothing. A memory that returns
    RESULTS conditions the next search on data it has already seen. The
    difference is enforced by which tables the queries name, so this
    class asserts the forbidden ones are named nowhere -- not in a
    query, not in a helper, not in a comment that a later edit might
    turn into a query."""

    FORBIDDEN_TABLES = (
        "oos_results",
        "optimization_results",
        "backtests",
        "deals",
        "monte_carlo_results",
        "walk_forward_results",
        "sensitivity_results",
        "approved_packages",
        "audit_results",
        "baselines",
        "candidate_backtests",
        "backtest_openings",
    )

    def test_the_scanner_sees_sql_and_not_prose(self) -> None:
        """Pins the scanner itself, because the first draft of it did NOT
        work: it stripped only the module docstring and then tripped over
        the dataclass docstrings that discuss `oos_results` and
        `UPDATE candidates` precisely in order to say they are excluded.
        A guard that fails on its own rationale would have been deleted
        rather than fixed."""
        assert "oos_results" in _executable_source(_QUERY_BEARING_SAMPLE)
        assert "oos_results" not in _executable_source('"""Never reads oos_results."""')
        assert "oos_results" not in _executable_source("# oos_results is excluded")

    def test_no_result_bearing_table_is_named_in_executable_code(self) -> None:
        """Docstrings and comments name them deliberately, to say they
        are excluded; only string literals reaching SQL and bare
        identifiers could actually read one. So the scan runs over
        tokens with every comment and string literal removed."""
        code = _executable_source(_module_source())
        offenders = [table for table in self.FORBIDDEN_TABLES if table in code]
        assert offenders == [], (
            f"attempt_memory's executable code names result-bearing tables {offenders!r}; "
            "coverage may be read, measurements may not"
        )

    def test_the_holdout_table_is_the_one_that_matters_most(self) -> None:
        """`oos_results` gets its own assertion because the fingerprint
        lookup spans campaigns: one campaign's single write-once holdout
        result reaching an authoring session would leak into the design
        of the next."""
        assert "oos_results" not in _executable_source(_module_source())

    def test_the_module_issues_no_write_statement(self) -> None:
        code = _executable_source(_module_source()).upper()
        for statement in ("INSERT ", "UPDATE ", "DELETE ", "DROP ", "CREATE "):
            assert statement not in code, f"attempt_memory must be read-only; found {statement!r}"

    def test_the_table_inventory_is_complete(self, conn: sqlite3.Connection) -> None:
        """`_ALL_SCHEMA_TABLES` is a restatement, so it is pinned against
        the live schema. Without this, a migration adding a new
        measurement table would leave the positive-half assertion below
        silently blind to it -- the check would keep passing while the
        thing it protects against became reachable."""
        live = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'"
            )
        }
        assert live == set(_ALL_SCHEMA_TABLES)

    def test_only_the_five_sanctioned_tables_are_read(self) -> None:
        """The positive half. A future edit that adds a join to some new
        measurement table nobody thought to list in `FORBIDDEN_TABLES`
        still trips this."""
        code = _executable_source(_module_source())
        named = {
            table
            for table in _ALL_SCHEMA_TABLES
            if table in code
        }
        assert named == {
            "strategy_designs",
            "campaigns",
            "candidates",
            "transition_log",
            "campaign_robustness_configs",
        }


class TestTheRestatedStateVocabularyIsPinned:
    """`_TERMINAL_CANDIDATE_STATES` is restated locally because
    `rtb.storage` may not import `rtb.campaign` (that package's
    `__init__` re-exports gates, which reach `rtb.tester`). A restatement
    drifts silently, so it is checked against the real enum here, where
    importing both is allowed."""

    def test_every_restated_state_is_a_real_candidate_state(self) -> None:
        real = {state.value for state in CandidateState}
        assert _TERMINAL_CANDIDATE_STATES <= real

    def test_the_terminal_states_match_the_state_machine(self) -> None:
        # Derived from the state machine, never hand-enumerated: a new terminal
        # state (CANDIDATE_POSITIVE_INCONCLUSIVE, migration 097) must count as
        # terminal here the moment it exists.
        from rtb.candidate_states import CANDIDATE_TERMINAL_STATES

        assert _TERMINAL_CANDIDATE_STATES == {
            state.value for state in CANDIDATE_TERMINAL_STATES
        }

    def test_a_positive_inconclusive_attempt_is_terminal_and_measured(self) -> None:
        # It spent the campaign's single OOS look after a real grid, so it must
        # keep triggering the measured-research warning.
        attempt = _attempt("20261101-xauusd-h1-macd-001", state="CANDIDATE_POSITIVE_INCONCLUSIVE")
        assert attempt.is_terminal is True
        assert attempt.reached_optimization is True
        assert attempt.spent_measurement is True

    def test_the_full_state_vocabulary_matches_the_enum(self) -> None:
        assert _CANDIDATE_STATES == {state.value for state in CandidateState}

    def test_the_failure_stage_vocabulary_matches_the_generation_enum(self) -> None:
        from rtb.flow.generation import GenerationStage

        assert _KNOWN_FAILURE_STAGES == {stage.value for stage in GenerationStage}

    def test_every_post_optimization_state_is_real(self) -> None:
        assert _POST_OPTIMIZATION_STATES <= {state.value for state in CandidateState}

    def test_no_pre_optimization_state_claims_a_completed_sweep(self) -> None:
        """The states a candidate passes through BEFORE its grid runs
        must not be in the set, or `reached_optimization` would report a
        sweep that never happened."""
        for state in (
            CandidateState.IDEA,
            CandidateState.GENERATED,
            CandidateState.COMPILED,
            CandidateState.SMOKE_TEST_PASSED,
            CandidateState.BACKTESTED,
        ):
            assert state.value not in _POST_OPTIMIZATION_STATES

    def test_rejection_is_excluded_because_it_is_reachable_from_anywhere(self) -> None:
        """`CANDIDATE_REJECTED` says nothing about how far a candidate
        got; `rejected_from_state` is the field that does."""
        assert CandidateState.CANDIDATE_REJECTED.value not in _POST_OPTIMIZATION_STATES


class TestTheReasonStringIsClassifiedNeverPassedThrough:
    """Every gate builds its audit reason as `reason or "<stage>:<verdict>"`,
    so a caller-supplied `reason=` overrides the clean default. A raw
    pass-through would be an open channel for exactly the measurements
    this module excludes -- open by accident rather than by decision."""

    def test_a_known_stage_token_classifies(self) -> None:
        assert _classify_stage("montecarlo:rejected") == "montecarlo"
        assert _classify_stage("oos:failed") == "oos"
        assert _classify_stage("optimization:pass=2") == "optimization"
        assert (
            _classify_stage(
                "winner-revalidation:inconclusive:no-retry-path:"
                "position=1:error=TickAttestationError"
            )
            == "winner-revalidation"
        )

    def test_free_text_carrying_numbers_is_dropped_entirely(self) -> None:
        """The leak this guard exists for."""
        assert _classify_stage("rejected because PF was 0.71 and DD 39.4%") is None
        assert _classify_stage("oos net_profit=-8661.87") is None

    def test_an_unknown_token_is_dropped_rather_than_reported(self) -> None:
        assert _classify_stage("somefuturestage:rejected") is None

    def test_a_bare_known_token_classifies(self) -> None:
        assert _classify_stage("oos") == "oos"

    def test_none_stays_none(self) -> None:
        assert _classify_stage(None) is None

    def test_every_known_token_round_trips(self) -> None:
        for token in _KNOWN_STAGE_TOKENS:
            assert _classify_stage(f"{token}:whatever") == token

    def test_every_post_optimization_stage_is_a_known_stage(self) -> None:
        assert _POST_OPTIMIZATION_STAGE_TOKENS <= _KNOWN_STAGE_TOKENS


class TestFamilyMemory:
    def test_the_trial_count_includes_unminted_designs(self, conn: sqlite3.Connection) -> None:
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _design(conn, campaign, "design-a", FINGERPRINT)
        _design(conn, campaign, "design-b", FINGERPRINT)
        _design(conn, campaign, "design-c", OTHER_FINGERPRINT)
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.prior_trial_count == 2
        assert memory.attempt_count == 2

    def test_the_deflation_count_adds_the_run_being_assessed(
        self, conn: sqlite3.Connection
    ) -> None:
        """The off-by-one is silent and always flatters: the run being
        measured is itself a draw from the search."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.prior_trial_count == 1
        assert memory.deflation_trial_count == 2

    def test_a_never_seen_family_still_counts_its_own_run(
        self, conn: sqlite3.Connection
    ) -> None:
        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.prior_trial_count == 0
        assert memory.deflation_trial_count == 1

    def test_a_null_fingerprint_yields_an_empty_memory(self, conn: sqlite3.Connection) -> None:
        """Pre-migration-017 rows carry no fingerprint and are invisible
        to anti-repetition by construction."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _design(conn, campaign, "design-a", None)
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(None)
        assert memory.prior_trial_count == 0
        assert memory.attempts == ()
        assert memory.fingerprint == ""

    def test_the_public_campaign_slug_is_reported_not_the_row_id(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.attempts[0].campaign_id == "20260805-eurusd-d1-macd-001"

    def test_the_family_spans_campaigns(self, conn: sqlite3.Connection) -> None:
        """Deliberate, and inherited from `prior_attempts_for()`: the
        same structure tried under a fresh campaign is still the same
        structure tried again."""
        first = _campaign(conn, "20260805-eurusd-d1-macd-001")
        second = _campaign(conn, "20260806-eurusd-d1-macd-002")
        _design(conn, first, "design-a", FINGERPRINT)
        _design(conn, second, "design-b", FINGERPRINT)
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.prior_trial_count == 2
        assert {attempt.campaign_id for attempt in memory.attempts} == {
            "20260805-eurusd-d1-macd-001",
            "20260806-eurusd-d1-macd-002",
        }

    def test_an_unminted_attempt_is_reported_not_dropped(
        self, conn: sqlite3.Connection
    ) -> None:
        """An interrupted earlier session is exactly what a reader most
        needs to see."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.commit()

        attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]
        assert attempt.generation_outcome == "DRAFTED"
        assert attempt.candidate_id is None
        assert attempt.candidate_state is None
        assert attempt.is_terminal is False


class TestRejectionStage:
    def test_the_stage_a_rejection_happened_at_is_recovered(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"fast_period": 12.0})
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        _reject(conn, campaign, candidate, "MONTE_CARLO_PASSED", "montecarlo:rejected")
        conn.commit()

        attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]
        assert attempt.candidate_state == "CANDIDATE_REJECTED"
        assert attempt.rejected_from_state == "MONTE_CARLO_PASSED"
        assert attempt.rejected_at_stage == "montecarlo"
        assert attempt.is_terminal is True

    def test_a_free_text_rejection_reason_reaches_the_caller_as_none(
        self, conn: sqlite3.Connection
    ) -> None:
        """End to end: a caller-supplied reason carrying numbers is
        classified away before it can reach a payload."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"fast_period": 12.0})
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        _reject(conn, campaign, candidate, "OPTIMIZED", "net_profit=-8661.87 pf=0.91")
        conn.commit()

        attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]
        assert attempt.rejected_at_stage is None
        assert attempt.rejected_from_state == "OPTIMIZED"


class TestTheOptimizerSelectedCellNeverLeaks:
    """The regression class for the defect this module's docstring is
    mostly about.

    A first draft reported each axis's absolute window, taking the
    centre from `candidates.params_json` on the documented belief that
    it held the design's mint-time defaults. `rtb.campaign.
    optimization_gate` overwrites that column with the optimizer's
    SELECTED cell on `BACKTESTED -> OPTIMIZED`, so every prior attempt
    that got past optimization was handing the next authoring session
    the previous search's answer under a key labelled "coverage".

    The old test passed because its fixture stopped at `GENERATED` and
    never triggered the overwrite -- a green assertion standing in for
    an unmeasured claim. These tests plant the winning value the way the
    gate does and then look for it."""

    WINNING_VALUE = 987.654321

    def _attempt_with_a_planted_winner(self, conn: sqlite3.Connection) -> None:
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"fast_period": 12.0})
        _robustness_config(conn, campaign, [{"name": "fast_period", "step": 2.0, "n_steps": 2}])
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        _optimize(conn, candidate, {"fast_period": self.WINNING_VALUE})
        conn.commit()

    def test_the_planted_winner_really_is_in_the_database(
        self, conn: sqlite3.Connection
    ) -> None:
        """Makes the two assertions below non-vacuous. `X not in Y` proves
        nothing when X was never anywhere -- so this pins that the fixture
        genuinely reproduces the production state, in BOTH the forbidden
        table and the sanctioned column the defect came through."""
        self._attempt_with_a_planted_winner(conn)
        stored_params = conn.execute("SELECT params_json FROM candidates").fetchone()[0]
        stored_best = conn.execute(
            "SELECT best_params_json FROM optimization_results"
        ).fetchone()[0]
        assert str(self.WINNING_VALUE) in stored_params
        assert str(self.WINNING_VALUE) in stored_best
        assert conn.execute("SELECT state FROM candidates").fetchone()[0] == "OPTIMIZED"

    def test_the_winning_value_appears_nowhere_in_the_memory(
        self, conn: sqlite3.Connection
    ) -> None:
        self._attempt_with_a_planted_winner(conn)
        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.attempt_count == 1  # the attempt IS reported...
        assert str(self.WINNING_VALUE) not in repr(memory)  # ...without its answer

    def test_the_winning_value_appears_nowhere_in_the_mcp_payload(
        self, conn: sqlite3.Connection
    ) -> None:
        """End to end, through the function an authoring session
        actually calls."""
        from rtb.flow.authoring import _family_memory_payload

        self._attempt_with_a_planted_winner(conn)
        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert str(self.WINNING_VALUE) not in json.dumps(_family_memory_payload(memory))

    def test_no_axis_carries_an_absolute_position_at_all(
        self, conn: sqlite3.Connection
    ) -> None:
        """The structural half: a `DeclaredAxis` has no field that could
        hold a point in the search space, so no future value written to
        `params_json` has anywhere to land."""
        import dataclasses

        fields = {field.name for field in dataclasses.fields(DeclaredAxis)}
        assert fields == {"name", "step", "n_steps"}
        for forbidden in (
            "centre", "center", "low", "high", "base", "best", "value",
            "declared_min", "declared_max", "min_value", "max_value",
        ):
            assert forbidden not in fields

    def test_params_json_is_named_nowhere_in_the_executable_source(self) -> None:
        """The column-level scan, alongside the table-level one. It is
        the specific mistake that was made, so it gets its own guard."""
        assert "params_json" not in _executable_source(_module_source())


class TestTheUnvalidatedColumnsAreClassified:
    """`reason` was classified from the start; its two neighbours were
    not. `rejected_from_state` became load-bearing when
    `reached_optimization` started reading it, and `failure_stage` is a
    caller-supplied `str` on the same payload with no production writer
    yet -- which makes an allow-list cheap now and awkward once one
    exists."""

    def test_an_attempt_parked_past_the_holdout_look_did_spend(
        self, conn: sqlite3.Connection
    ) -> None:
        """The population `measured_count` exists for, finally pinned.

        `OUT_OF_SAMPLE_PASSED` is the state CLAUDE.md and the MCP tool
        description both cite as the reason the terminal-count pair was
        rejected as a predicate: it has spent the campaign's write-once
        holdout look and is in neither `approved_count` nor
        `rejected_count`. Nothing in the suite built it until now."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"a": 1.0})
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        _optimize(conn, candidate, {"a": 3.0})
        conn.execute(
            "INSERT INTO oos_results (campaign_id, candidate_id, passed, metrics_json, "
            " recorded_at_utc) VALUES (?, ?, 1, '{}', '2026-08-05T05:00:00Z')",
            (campaign, candidate),
        )
        conn.execute(
            "UPDATE candidates SET state='OUT_OF_SAMPLE_PASSED' WHERE id=?", (candidate,)
        )
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.approved_count == 0 and memory.rejected_count == 0
        assert memory.measured_count == 1
        assert memory.attempts[0].spent_measurement is True

    def test_a_pre_optimization_stage_leaves_the_sweep_unknown(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"a": 1.0})
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        _reject(conn, campaign, candidate, "net_profit=-8661.87", "compile:rejected")
        conn.commit()

        attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]
        assert attempt.rejected_from_state is None
        assert attempt.reached_optimization is None

    def test_a_post_optimization_stage_survives_a_dropped_from_state(
        self, conn: sqlite3.Connection
    ) -> None:
        """The stage rescues what the dropped state cannot answer.

        Every token in `_POST_OPTIMIZATION_STAGE_TOKENS` is reachable
        only from a state past the grid, so a `montecarlo` rejection
        proves the sweep happened even when the `from_state` beside it
        is junk and gets filtered away. Keying on `optimization` alone
        answered `None` here -- the under-count direction, on the
        most-driven population this memory holds."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"a": 1.0})
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        _reject(conn, campaign, candidate, "net_profit=-8661.87", "montecarlo:rejected")
        conn.commit()

        attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]
        assert attempt.rejected_from_state is None
        assert attempt.rejected_at_stage == "montecarlo"
        assert attempt.reached_optimization is True
        assert attempt.spent_measurement is True

    def test_a_real_state_survives(self, conn: sqlite3.Connection) -> None:
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"a": 1.0})
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        _reject(conn, campaign, candidate, "SENSITIVITY_PASSED", "montecarlo:rejected")
        conn.commit()

        attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]
        assert attempt.rejected_from_state == "SENSITIVITY_PASSED"
        assert attempt.reached_optimization is True

    def test_a_free_text_failure_stage_is_dropped(self, conn: sqlite3.Connection) -> None:
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.execute(
            "UPDATE strategy_designs SET status='GENERATION_FAILED', "
            " failure_stage='crashed after 3 trades netting -812.44', "
            " finalized_at_utc='2026-08-05T02:00:00Z' WHERE design_id='design-a'"
        )
        conn.commit()

        attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]
        assert attempt.generation_outcome == "GENERATION_FAILED"
        assert attempt.failure_stage is None

    def test_a_real_generation_stage_survives(self, conn: sqlite3.Connection) -> None:
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.execute(
            "UPDATE strategy_designs SET status='GENERATION_FAILED', failure_stage='static', "
            " finalized_at_utc='2026-08-05T02:00:00Z' WHERE design_id='design-a'"
        )
        conn.commit()

        attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]
        assert attempt.failure_stage == "static"


class TestAnUnknowableSweepIsNoneNotFalse:
    """`BACKTESTED` with no rejection row is the case neither answer
    fits. The driver's INCONCLUSIVE stop -- a `NoSelectablePointError`
    that is not the all-unprofitable one -- leaves the candidate there
    AFTER dispatching the whole grid; a candidate simply not driven
    further sits in exactly the same place. Nothing distinguishes them,
    so `False` would be a positive claim the data cannot support."""

    def _backtested(self, conn: sqlite3.Connection) -> None:
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"a": 1.0})
        _robustness_config(conn, campaign, [{"name": "a", "step": 1.0, "n_steps": 2}])
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        for state in ("COMPILED", "SMOKE_TEST_PASSED", "BACKTESTED"):
            conn.execute("UPDATE candidates SET state=? WHERE id=?", (state, candidate))
        conn.commit()

    def test_backtested_without_a_rejection_is_unknown(
        self, conn: sqlite3.Connection
    ) -> None:
        self._backtested(conn)
        attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]
        assert attempt.reached_optimization is None
        assert attempt.declared_grid_points is None

    def test_a_recorded_pass_settles_it_whatever_the_state_says(
        self, conn: sqlite3.Connection
    ) -> None:
        self._backtested(conn)
        conn.execute("UPDATE candidates SET optimization_passes=1 WHERE state='BACKTESTED'")
        conn.commit()
        attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]
        assert attempt.reached_optimization is True
        assert attempt.declared_grid_points == 5

    def test_an_early_state_is_a_confident_no(self, conn: sqlite3.Connection) -> None:
        """`None` is for the unknowable, not for everything unproven. A
        design that only ever compiled genuinely swept nothing."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-002")
        candidate = _candidate(conn, campaign, "cand-002", {"a": 1.0})
        _design(conn, campaign, "design-b", OTHER_FINGERPRINT)
        _mint(conn, "design-b", candidate)
        conn.execute("UPDATE candidates SET state='COMPILED' WHERE id=?", (candidate,))
        conn.commit()
        attempt = AttemptMemoryRepository(conn).family_memory(OTHER_FINGERPRINT).attempts[0]
        assert attempt.reached_optimization is False


class TestMeasuredCount:
    """The predicate the operator protocol's stop rule reads. Both
    obvious alternatives are wrong in opposite directions, so this pins
    the population each of them gets wrong."""

    def test_a_generation_failure_spent_no_measurement(
        self, conn: sqlite3.Connection
    ) -> None:
        """`prior_trial_count` counts it and would stop the session over
        its own failed compile."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.execute(
            "UPDATE strategy_designs SET status='GENERATION_FAILED', failure_stage='static',"
            " finalized_at_utc='2026-08-05T02:00:00Z' WHERE design_id='design-a'"
        )
        conn.commit()
        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.prior_trial_count == 1
        assert memory.measured_count == 0

    def test_a_non_terminal_attempt_past_optimization_did_spend(
        self, conn: sqlite3.Connection
    ) -> None:
        """`approved_count + rejected_count` are both zero here while the
        attempt has measured a full in-sample grid.

        NAMED FOR WHAT THE FIXTURE BUILDS. An earlier version called this
        'past oos' and claimed the attempt 'already spent the campaign's
        write-once holdout look', which `_optimize()` does not do -- it
        stops at `OPTIMIZED`, one state before the look is dispatched.
        The sibling test below covers the state the stop rule actually
        exists for."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"a": 1.0})
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        for state in ("COMPILED", "SMOKE_TEST_PASSED", "BACKTESTED"):
            conn.execute("UPDATE candidates SET state=? WHERE id=?", (state, candidate))
        _optimize(conn, candidate, {"a": 3.0})
        conn.commit()
        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.approved_count == 0 and memory.rejected_count == 0
        assert memory.measured_count == 1


class TestTheDeflationCountCountsConfigurations:
    """`deflation_trial_count` counts parameter CONFIGURATIONS, not
    designs.

    Nothing tested this against a grid-bearing family before, which is
    how the count sat at "one design = one trial" while a single design
    swept up to a hundred cells and kept the best. That is the casino
    arithmetic the deflated Sharpe exists to charge for, and counting
    designs made the correction understate the search by the size of the
    grid.
    """

    def test_the_count_matches_a_hand_computation(self, conn: sqlite3.Connection) -> None:
        """Independent check, derived on paper rather than from the code.

        Two prior attempts on one family:
          A — swept, axes at n_steps 2 and 1, one pass
              -> (2*2+1) * (2*1+1) = 5 * 3 = 15 configurations
          B — drafted and never driven
              -> 1 (it looked at the family once and swept nothing)
        Plus the run being assessed, which is itself one draw -> +1

        TOTAL = 15 + 1 + 1 = 17.

        Under the old design-counting rule the same family gave
        2 + 1 = 3, so the assertion below fails against the previous
        implementation rather than merely restating the new one."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"a": 1.0, "b": 2.0})
        _robustness_config(
            conn,
            campaign,
            [
                {"name": "a", "step": 1.0, "n_steps": 2},
                {"name": "b", "step": 1.0, "n_steps": 1},
            ],
        )
        _design(conn, campaign, "design-swept", FINGERPRINT)
        _design(conn, campaign, "design-drafted", FINGERPRINT)
        _mint(conn, "design-swept", candidate)
        _optimize(conn, candidate, {"a": 3.0, "b": 2.0})
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.attempts[0].declared_grid_points == 15
        assert memory.attempts[0].search_breadth == 15
        assert memory.attempts[1].search_breadth == 1
        assert memory.deflation_trial_count == 17
        # The design count is still available and still says 2 — the two
        # answer different questions and both stay on the object.
        assert memory.prior_trial_count == 2

    def test_a_family_that_never_swept_degrades_to_the_design_count(
        self, conn: sqlite3.Connection
    ) -> None:
        """The floor is what makes the change safe: with no grid anywhere
        the sum is one per attempt, i.e. exactly what counting designs
        gave. Nothing gets harsher without a measured sweep behind it."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        for index in range(3):
            _design(conn, campaign, f"design-{index}", FINGERPRINT)
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.deflation_trial_count == memory.prior_trial_count + 1 == 4

    def test_a_never_seen_family_still_deflates_against_one(
        self, conn: sqlite3.Connection
    ) -> None:
        """The run being assessed is itself a draw. Zero would make
        `expected_maximum_sharpe()` refuse (no maximum over an empty
        search) and the block would report the search as uncounted."""
        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.deflation_trial_count == 1

    def test_a_wider_grid_charges_more(self, conn: sqlite3.Connection) -> None:
        """The property the whole change buys, asserted as a COMPARISON.

        One design either way; only the sweep differs. Under the old
        design-counting rule both families returned 2, so the relation
        this test names did not exist. A first version built only the
        wide family and asserted a single pair, which pins a value but
        never the relation in its own name."""
        narrow_conn = connect(":memory:")
        wide_conn = conn
        counts = {}
        for label, target, n_steps in (
            ("narrow", narrow_conn, 1),
            ("wide", wide_conn, 25),
        ):
            campaign = _campaign(target, "20260805-eurusd-d1-macd-001")
            candidate = _candidate(target, campaign, "cand-001", {"a": 1.0})
            _robustness_config(
                target, campaign, [{"name": "a", "step": 1.0, "n_steps": n_steps}]
            )
            _design(target, campaign, f"design-{label}", FINGERPRINT)
            _mint(target, f"design-{label}", candidate)
            _optimize(target, candidate, {"a": 3.0})
            target.commit()
            memory = AttemptMemoryRepository(target).family_memory(FINGERPRINT)
            assert memory.prior_trial_count == 1, label
            counts[label] = memory.deflation_trial_count
        narrow_conn.close()

        # 2*1+1 = 3 configurations against 2*25+1 = 51, plus the run.
        assert counts["narrow"] == 4
        assert counts["wide"] == 52
        assert counts["wide"] > counts["narrow"]


class TestMultiPassOptimization:
    def test_the_grid_count_scales_with_the_pass_count(
        self, conn: sqlite3.Connection
    ) -> None:
        """`OPTIMIZED -> OPTIMIZED` is a real edge and `max_optimization_
        passes` exists to bound it. Reporting one pass's worth for an
        attempt that ran three understates the search threefold, in the
        flattering direction."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"a": 1.0})
        _robustness_config(conn, campaign, [{"name": "a", "step": 1.0, "n_steps": 2}])
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        _optimize(conn, candidate, {"a": 3.0})
        conn.execute("UPDATE candidates SET optimization_passes=3 WHERE id=?", (candidate,))
        conn.commit()

        attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]
        assert attempt.optimization_passes == 3
        assert attempt.declared_grid_points == 15  # 5 per pass * 3

    def test_a_measured_grid_never_reports_zero_passes(
        self, conn: sqlite3.Connection
    ) -> None:
        """`record_optimization_rejection()` never increments the
        column, so an all-points-unprofitable attempt sits at 0 with its
        grid genuinely measured. One pass is the floor."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"a": 1.0})
        _robustness_config(conn, campaign, [{"name": "a", "step": 1.0, "n_steps": 2}])
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        for state in ("COMPILED", "SMOKE_TEST_PASSED", "BACKTESTED"):
            conn.execute("UPDATE candidates SET state=? WHERE id=?", (state, candidate))
        _reject(
            conn, campaign, candidate, "BACKTESTED",
            "optimization:rejected:all_points_unprofitable:points=5:min_trades=10",
        )
        conn.commit()

        attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]
        assert attempt.optimization_passes == 0
        assert attempt.declared_grid_points == 5


class TestFixedPlanBreadth:
    def test_a_known_zero_axis_plan_reports_one_point_per_pass(
        self, conn: sqlite3.Connection
    ) -> None:
        """A fixed plan has one measured point, not an absent breadth."""
        campaign = _campaign(conn, "20260805-eurusd-d1-fixed-plan-001")
        candidate = _candidate(conn, campaign, "cand-fixed-001", {})
        _robustness_config(conn, campaign, [])
        _design(conn, campaign, "design-fixed", FINGERPRINT)
        _mint(conn, "design-fixed", candidate)
        for state in ("COMPILED", "SMOKE_TEST_PASSED", "BACKTESTED"):
            conn.execute("UPDATE candidates SET state=? WHERE id=?", (state, candidate))
        _reject(conn, campaign, candidate, "BACKTESTED", "optimization:rejected")
        conn.commit()

        attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]
        assert attempt.reached_optimization is True
        assert attempt.declared_grid_points == 1
        assert attempt.search_breadth == 1

    def test_unreached_or_unknown_fixed_plan_keeps_no_declared_breadth(self) -> None:
        unreached = _attempt("fixed-unreached", state="COMPILED")
        unknown = _attempt("fixed-unknown", state="BACKTESTED")

        assert unreached.reached_optimization is False
        assert unknown.reached_optimization is None
        assert unreached.declared_grid_points is None
        assert unknown.declared_grid_points is None


class TestDeclaredCoverage:
    def test_the_axis_shape_is_reported_relative(self, conn: sqlite3.Connection) -> None:
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _robustness_config(
            conn,
            campaign,
            [{"name": "fast_period", "step": 2.0, "n_steps": 2, "min_value": 8.0}],
        )
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        axis = memory.attempts[0].declared_axes[0]
        assert axis.name == "fast_period"
        assert axis.step == 2.0
        assert axis.n_steps == 2
        # The declared bound is READ from the config and DROPPED, not
        # carried. It is an absolute coordinate: a grid that ran proves
        # the generator's pre-flight passed, pinning the base into
        # [min + n*step, max - n*step], which tight bounds collapse to
        # one value -- the previous winner on a second pass.
        assert not hasattr(axis, "declared_min")

    def test_a_campaign_with_no_pinned_config_reports_no_axes(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.attempts[0].declared_axes == ()

    def test_a_boolean_step_is_refused(self, conn: sqlite3.Connection) -> None:
        """`bool` is an `int` subclass in Python, so a JSON `true` would
        otherwise silently become a `1.0` step."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _robustness_config(conn, campaign, [{"name": "flag", "step": True, "n_steps": 1}])
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.attempts[0].declared_axes == ()

    def test_an_unconvertible_integer_step_is_refused_not_raised(
        self, conn: sqlite3.Connection
    ) -> None:
        """JSON carries arbitrary-precision integers and `float(10**400)`
        raises `OverflowError`, which derives from `ArithmeticError` and
        would escape every `except` clause on the MCP authoring
        boundary."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        conn.execute(
            "INSERT INTO campaign_robustness_configs (campaign_id, walk_forward_json, "
            " sensitivity_json, monte_carlo_json, optimization_json, recorded_at_utc) "
            "VALUES (?, '{}', '{}', '{}', ?, '2026-08-05T00:00:00Z')",
            (campaign, '{"axes": [{"name": "x", "step": ' + "9" * 400 + ', "n_steps": 1}]}'),
        )
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.attempts[0].declared_axes == ()

    def test_one_bad_entry_drops_every_axis_not_just_itself(
        self, conn: sqlite3.Connection
    ) -> None:
        """Keeping the survivors publishes a confident grid-point count
        for a grid that had more axes than were parsed, and drops the
        unparsed axis from `declared_axis_names` -- telling the operator
        an axis was never declared when it was. A single-axis fixture
        cannot tell `continue`-then-empty from `return ()`, which is why
        the earlier tests here missed it."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _robustness_config(
            conn,
            campaign,
            [
                {"name": "a", "step": 1.0, "n_steps": 2},
                {"name": "b", "step": True, "n_steps": 2},
            ],
        )
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.attempts[0].declared_axes == ()
        assert memory.declared_axis_names == ()

    def test_a_non_dict_entry_drops_every_axis_too(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _robustness_config(conn, campaign, [{"name": "a", "step": 1.0, "n_steps": 2}, "nope"])
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.attempts[0].declared_axes == ()

    def test_a_malformed_config_costs_context_never_an_exception(
        self, conn: sqlite3.Connection
    ) -> None:
        """The right failure mode for an advisory read whose whole
        purpose is saving time."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        conn.execute(
            "INSERT INTO campaign_robustness_configs (campaign_id, walk_forward_json, "
            " sensitivity_json, monte_carlo_json, optimization_json, recorded_at_utc) "
            "VALUES (?, '{}', '{}', '{}', 'not json at all', '2026-08-05T00:00:00Z')",
            (campaign,),
        )
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.attempts[0].declared_axes == ()

    def test_declared_axis_names_are_collected_across_every_attempt(
        self, conn: sqlite3.Connection
    ) -> None:
        first = _campaign(conn, "20260805-eurusd-d1-macd-001")
        second = _campaign(conn, "20260806-eurusd-d1-macd-002")
        _robustness_config(conn, first, [{"name": "fast_period", "step": 2.0, "n_steps": 2}])
        _robustness_config(conn, second, [{"name": "slow_period", "step": 4.0, "n_steps": 2}])
        _design(conn, first, "design-a", FINGERPRINT)
        _design(conn, second, "design-b", FINGERPRINT)
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.declared_axis_names == ("fast_period", "slow_period")

    def test_an_attempt_that_never_optimized_sweeps_nothing(
        self, conn: sqlite3.Connection
    ) -> None:
        """The campaign pins its axes before any candidate drives, so a
        design that died at `DRAFTED` still DECLARES them. Telling an
        operator that window was 'already swept' would make them skip
        work nobody did."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _robustness_config(conn, campaign, [{"name": "fast_period", "step": 2.0, "n_steps": 2}])
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.declared_axis_names == ("fast_period",)
        assert memory.swept_axis_names == ()
        assert memory.attempts[0].reached_optimization is None

    def test_an_attempt_past_optimization_did_sweep(self, conn: sqlite3.Connection) -> None:
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"fast_period": 12.0})
        _robustness_config(conn, campaign, [{"name": "fast_period", "step": 2.0, "n_steps": 2}])
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        _optimize(conn, candidate, {"fast_period": 14.0})
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.attempts[0].reached_optimization is True
        assert memory.swept_axis_names == ("fast_period",)

    def test_a_rejection_after_optimizing_still_counts_as_swept(
        self, conn: sqlite3.Connection
    ) -> None:
        """REGRESSION. A first version of `reached_optimization` tested
        the CURRENT state, and a gate rejection overwrites it with
        `CANDIDATE_REJECTED` whatever the candidate had reached -- so
        every attempt driven to Monte Carlo and turned down there
        reported `False` and vanished from `swept_axis_names`. That is
        the most-driven, most-informative set this memory holds, and the
        operator would have been told nothing was swept and re-spent a
        full grid of real terminal backtests. Both blind reviewers found
        it independently. `rejected_from_state` is the answer and it was
        already on the row."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"fast_period": 12.0})
        _robustness_config(conn, campaign, [{"name": "fast_period", "step": 2.0, "n_steps": 2}])
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        _optimize(conn, candidate, {"fast_period": 14.0})
        _reject(conn, campaign, candidate, "MONTE_CARLO_PASSED", "montecarlo:rejected")
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        attempt = memory.attempts[0]
        assert attempt.candidate_state == "CANDIDATE_REJECTED"
        assert attempt.rejected_from_state == "MONTE_CARLO_PASSED"
        assert attempt.reached_optimization is True
        assert memory.swept_axis_names == ("fast_period",)
        assert attempt.declared_grid_points == 5  # 2 * 2 + 1

    def test_a_rejection_with_no_audit_row_is_unknown_not_false(
        self, conn: sqlite3.Connection
    ) -> None:
        """`False` is a positive claim that no sweep happened. With no
        surviving transition row there is nothing to support it."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"fast_period": 12.0})
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        conn.execute("UPDATE candidates SET state='CANDIDATE_REJECTED' WHERE id=?", (candidate,))
        conn.commit()

        attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]
        assert attempt.rejected_from_state is None
        assert attempt.reached_optimization is None

    def test_declared_grid_points_is_none_when_no_grid_ran(
        self, conn: sqlite3.Connection
    ) -> None:
        """A declared grid that never ran visited nothing."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _robustness_config(
            conn,
            campaign,
            [{"name": "a", "step": 1.0, "n_steps": 2}, {"name": "b", "step": 1.0, "n_steps": 1}],
        )
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.commit()

        attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]
        assert attempt.declared_axes != ()
        assert attempt.declared_grid_points is None

    def test_declared_grid_points_is_the_cross_product(
        self, conn: sqlite3.Connection
    ) -> None:
        """`prod(2 * n_steps + 1)`, matching the grid generator: two
        axes at 2 and 1 steps give 5 * 3 = 15 configurations, which is
        the number `prior_trial_count` records as 1."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"a": 1.0, "b": 2.0})
        _robustness_config(
            conn,
            campaign,
            [{"name": "a", "step": 1.0, "n_steps": 2}, {"name": "b", "step": 1.0, "n_steps": 1}],
        )
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        _optimize(conn, candidate, {"a": 3.0, "b": 2.0})
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.attempts[0].declared_grid_points == 15
        assert memory.prior_trial_count == 1

    def test_an_all_points_unprofitable_rejection_counts_as_swept(
        self, conn: sqlite3.Connection
    ) -> None:
        """REGRESSION, and the case BOTH blind reviewers found after the
        first correction. `record_optimization_rejection()` fires when
        EVERY point of a fully measured grid came back unprofitable, and
        it transitions from `BACKTESTED` -- a state that sits BEFORE
        `OPTIMIZED`. So the most expensive sweep a candidate can run was
        reported as never having happened, while the same row said
        `rejected_at_stage == 'optimization'` beside it.

        The from_state here is what production actually writes
        (`rtb.campaign.machine.transition` passes `current.value`), not
        a convenient one: every other rejection fixture in this file
        plants a post-optimization state, which is why the defect
        survived a correction aimed straight at it."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"fast_period": 12.0})
        _robustness_config(conn, campaign, [{"name": "fast_period", "step": 2.0, "n_steps": 2}])
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        for state in ("COMPILED", "SMOKE_TEST_PASSED", "BACKTESTED"):
            conn.execute("UPDATE candidates SET state=? WHERE id=?", (state, candidate))
        _reject(
            conn,
            campaign,
            candidate,
            "BACKTESTED",
            "optimization:rejected:all_points_unprofitable:points=25:min_trades=10",
        )
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        attempt = memory.attempts[0]
        assert attempt.rejected_from_state == "BACKTESTED"
        assert attempt.rejected_at_stage == "optimization"
        assert attempt.reached_optimization is True
        assert attempt.declared_grid_points == 5
        assert memory.swept_axis_names == ("fast_period",)

    def test_a_partially_malformed_config_reports_no_axes_at_all(
        self, conn: sqlite3.Connection
    ) -> None:
        """A skipped entry poisons the whole set. Keeping the survivors
        would publish a confident grid-point count for a grid that had
        more axes than were parsed -- a wrong number, worse than the
        absent one this parser promises everywhere else."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _robustness_config(
            conn,
            campaign,
            [
                {"name": "a", "step": 1.0, "n_steps": 2},
                {"name": "b", "step": 1.0, "n_steps": "two"},
            ],
        )
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.attempts[0].declared_axes == ()

    def test_a_rejection_alone_does_not_prove_a_sweep(self, conn: sqlite3.Connection) -> None:
        """`CANDIDATE_REJECTED` is reachable from every state including
        `GENERATED`, so it says nothing about whether a grid ran.
        `rejected_from_state` is the field that answers that."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        candidate = _candidate(conn, campaign, "cand-001", {"fast_period": 12.0})
        _robustness_config(conn, campaign, [{"name": "fast_period", "step": 2.0, "n_steps": 2}])
        _design(conn, campaign, "design-a", FINGERPRINT)
        _mint(conn, "design-a", candidate)
        _reject(conn, campaign, candidate, "GENERATED", "compile:rejected")
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        assert memory.attempts[0].reached_optimization is False
        assert memory.attempts[0].rejected_from_state == "GENERATED"
        assert memory.swept_axis_names == ()

    def test_the_campaign_in_sample_window_is_reported(self, conn: sqlite3.Connection) -> None:
        """A declaration, not a measurement -- and the one field that
        separates 'we tried this' from 'we tried this over a different
        stretch of history', which is legitimate new work."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _design(conn, campaign, "design-a", FINGERPRINT)
        conn.commit()

        attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]
        assert attempt.campaign_train_start_utc == "2024-01-01T00:00:00Z"
        assert attempt.campaign_train_end_utc == "2025-01-01T00:00:00Z"


class TestSaturation:
    def test_a_family_below_the_floor_is_not_saturated(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        for index in range(SATURATION_ATTEMPT_FLOOR - 1):
            _design(conn, campaign, f"design-{index}", FINGERPRINT)
        conn.commit()

        assert AttemptMemoryRepository(conn).family_memory(FINGERPRINT).is_saturated is False

    def test_repeated_attempts_with_none_approved_are_saturated(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        for index in range(SATURATION_ATTEMPT_FLOOR):
            _design(conn, campaign, f"design-{index}", FINGERPRINT)
        conn.commit()

        assert AttemptMemoryRepository(conn).family_memory(FINGERPRINT).is_saturated is True

    def test_one_approval_clears_saturation_however_many_attempts(self) -> None:
        """Built from `PriorAttempt` objects rather than through SQLite,
        and deliberately so: reaching `APPROVED_FOR_DEMO` in the database
        requires an `approved_packages` row
        (`candidates_require_approved_package`), and faking one would
        mean this test writing to a table `attempt_memory` exists not to
        read. The property under test is the counting rule, not the
        trigger."""
        attempts = tuple(
            _attempt(f"design-{index}", state=None) for index in range(SATURATION_ATTEMPT_FLOOR + 1)
        ) + (_attempt("design-winner", state="APPROVED_FOR_DEMO"),)
        memory = FamilyMemory(
            fingerprint=FINGERPRINT, prior_trial_count=len(attempts), attempts=attempts
        )

        assert memory.approved_count == 1
        assert memory.attempt_count > SATURATION_ATTEMPT_FLOOR
        assert memory.is_saturated is False

    def test_the_outcome_counts_partition_the_attempts(
        self, conn: sqlite3.Connection
    ) -> None:
        """Every attempt lands in exactly one bucket, so a reader can
        form their own view instead of inheriting `is_saturated`'s."""
        campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
        _design(conn, campaign, "design-drafted", FINGERPRINT)
        _design(conn, campaign, "design-rejected", FINGERPRINT)
        candidate = _candidate(conn, campaign, "cand-001", {"fast_period": 12.0})
        _mint(conn, "design-rejected", candidate)
        _reject(conn, campaign, candidate, "OPTIMIZED", "optimization:unselectable")
        conn.commit()

        memory = AttemptMemoryRepository(conn).family_memory(FINGERPRINT)
        total = (
            memory.approved_count
            + memory.rejected_count
            + memory.generation_failed_count
            + memory.unfinished_count
        )
        assert total == memory.attempt_count == 2


def test_screening_rejection_is_classified_without_exposing_decision_text(
    conn: sqlite3.Connection,
) -> None:
    campaign = _campaign(conn, "20260805-eurusd-d1-macd-001")
    candidate = _candidate(conn, campaign, "cand-001", {"period": 14})
    _design(conn, campaign, "design-screened", FINGERPRINT)
    _mint(conn, "design-screened", candidate)
    _reject(
        conn, campaign, candidate, "OPTIMIZED",
        "operator:screening-rejected:justification=profit=123;measurements=9",
    )
    conn.commit()

    attempt = AttemptMemoryRepository(conn).family_memory(FINGERPRINT).attempts[0]

    assert attempt.rejected_at_stage == "screening"
    assert "profit" not in repr(attempt)
    assert "measurements" not in repr(attempt)
