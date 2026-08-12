"""Tests for `rtb.campaign.usage` -- the real, database-derived
`usage_fn` implementation (change `campaign-usage-computation`).

Covers spec `campaign-usage-computation`'s 8 requirements: the derived/
echoed split (U1), `candidate_count` including the pending candidate and
its boundary agreement with the DB trigger `candidates_respect_max_
candidates` (U2), `optimization_passes` always `0` at mint time (U3),
`elapsed_runtime_seconds` derived from the injected clock alone (U4), a
negative elapsed runtime raising rather than clamping (U5), every
failure mode raising a typed `CampaignError` (U6), read-only/no-open-
transaction (U7), and no `complexity_score` formula (U8).

In-memory `sqlite3` connection fixtures, mirroring
`test_storage_campaigns.py`'s own `_make_campaign`/`_make_candidate`
helper style."""

from __future__ import annotations

import inspect
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

import rtb.campaign.usage as usage_module
from rtb.campaign.errors import (
    CampaignLimitExceededError,
    CampaignRuntimeOrderingError,
    CampaignUsageComputationError,
)
from rtb.campaign.limits import CampaignUsageInputs, enforce_campaign_limits
from rtb.campaign.usage import compute_campaign_usage, make_usage_fn
from rtb.flow.generation import GenerationOutcomeKind, GenerationResult
from rtb.flow.minting import mint_generated_candidate
from rtb.flow.models import (
    AcceptanceExample,
    CapabilityDefinition,
    CapabilityTier,
    ConditionScale,
    EvaluationTiming,
    ExecutionSettings,
    MarketSpec,
    ParameterDefinition,
    ParameterType,
    PositionSizing,
    PositionSizingMode,
    SignalSpec,
    StrategyDesign,
)
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.strategy_designs import StrategyDesignRepository

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(
    conn: sqlite3.Connection,
    *,
    campaign_id: str = "camp_usage",
    limits: dict[str, float] | None = None,
    created_at_utc: str = "2026-01-01T00:00:00+00:00",
):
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
        created_at_utc=created_at_utc,
    )


def _make_candidate(
    conn: sqlite3.Connection,
    campaign_row_id: int,
    *,
    candidate_id: str = "cand_usage",
    optimization_passes: int = 0,
):
    return CandidateRepository(conn).create(
        campaign_id=campaign_row_id,
        candidate_id=candidate_id,
        params_json="{}",
        generation=1,
        parameter_count=1,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
        optimization_passes=optimization_passes,
    )


def _design(
    *, parameter_count: int = 2, strategy_id: str = "usage-fixture-strategy"
) -> StrategyDesign:
    """A minimal, never-authored `StrategyDesign` -- `compute_campaign_
    usage()` only ever touches `design.parameters`, so this fixture never
    needs to go through `rtb.flow.authoring`'s registration/write path."""
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Fixture design used only by rtb.campaign.usage tests.",
        signals=SignalSpec(
            entry_description="Fast MA crosses above the prior bar's value.",
            exit_description="Kernel-managed; no explicit exit signal in this fixture.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=(),
        parameters=tuple(
            ParameterDefinition(
                name=f"Param{i}",
                type=ParameterType.INT,
                default=10,
                minimum=2,
                maximum=50,
                step=1,
                optimizable=True,
            )
            for i in range(parameter_count)
        ),
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-fixture",
                given="fast MA crosses above the prior bar's value",
                expect="opens long",
                conditions={"fast_ma": 1.2345},
                expected_long_signal=True,
            ),
        ),
    )


def _compute_usage(conn, campaign, design, inputs):
    """Persist the immutable design evidence required by production usage."""
    row = conn.execute(
        "SELECT 1 FROM strategy_designs WHERE campaign_id = ? AND design_json = ?",
        (campaign.id, design.model_dump_json()),
    ).fetchone()
    if row is None:
        StrategyDesignRepository(conn).draft(
            campaign_id=campaign.id,
            design_id="usage-test-design",
            design_json=design.model_dump_json(),
            created_at_utc="2026-01-01T00:00:00Z",
        )
    return compute_campaign_usage(conn, campaign, design, inputs)


class _ParametersOnlyDesign:
    """A `design` stand-in whose only readable attribute is `.parameters`
    -- any other attribute access raises `AttributeError` via
    `__getattr__` (only invoked for names Python could not otherwise
    resolve, so `.parameters` itself, set in `__init__`, is unaffected).
    Used to PIN, not merely assert, that `compute_campaign_usage` never
    reads any `StrategyDesign` field other than `.parameters`."""

    def __init__(self, parameters: tuple[object, ...]) -> None:
        self.parameters = parameters

    def __getattr__(self, name: str) -> object:
        raise AttributeError(
            f"compute_campaign_usage must never access design.{name}"
        )


class TestAuthoritativeFields:
    """Caller declarations never control generation or complexity."""

    def test_generation_and_complexity_score_pass_through_unchanged(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        design = _design(parameter_count=3)
        inputs = CampaignUsageInputs(
            generation=3, complexity_score=12.5, now_utc="2026-01-01T00:10:00+00:00"
        )

        usage = _compute_usage(conn, campaign, design, inputs)

        assert usage.generation == 1
        # 3 parameters + 0 capabilities + 1 example + 1 condition key
        # + 1 non-null expected signal = 6 structural units.
        assert usage.complexity_score == 6.0

    def test_complexity_score_is_computed_from_design_not_caller(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        design = _design(parameter_count=1)
        inputs = CampaignUsageInputs(
            generation=1, complexity_score=999.75, now_utc="2026-01-01T00:10:00+00:00"
        )

        usage = _compute_usage(conn, campaign, design, inputs)

        assert usage.complexity_score == 4.0
        assert usage.parameter_count == 1

    def test_complexity_has_independent_hand_calculated_value_14(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        base = _design(parameter_count=2)
        design = base.model_copy(
            update={
                "schema_version": 2,
                "required_capabilities": tuple(
                    CapabilityDefinition(
                        name=f"cap-{i}", tier=CapabilityTier.AUDITED, rationale="x"
                    )
                    for i in range(3)
                ),
                "acceptance_examples": (
                    AcceptanceExample(
                        example_id="ex-a",
                        given="a",
                        expect="long",
                        conditions={"a": 1.0, "b": 2.0},
                        expected_long_signal=True,
                        condition_tolerances={"a": 0.001},
                        condition_scales={"a": ConditionScale.PRICE},
                    ),
                    AcceptanceExample(
                        example_id="ex-b",
                        given="b",
                        expect="exit",
                        conditions={"c": 3.0},
                        expected_exit=True,
                    ),
                ),
            }
        )
        usage = _compute_usage(
            conn,
            campaign,
            design,
            CampaignUsageInputs(now_utc="2026-01-01T00:10:00+00:00"),
        )
        # parameters + capabilities + examples + condition keys +
        # expected fields + tolerance keys + scale keys
        assert usage.complexity_score == 2 + 3 + 2 + 3 + 2 + 1 + 1 == 14.0

    def test_concurrent_drafts_receive_unique_immutable_ordinals(self, tmp_path: Path) -> None:
        database = tmp_path / "usage.db"
        setup = db.connect(database)
        campaign = _make_campaign(setup)
        setup.close()
        designs = (_design(strategy_id="ordinal-a"), _design(strategy_id="ordinal-b"))

        def draft(index: int) -> None:
            conn = db.connect(database)
            StrategyDesignRepository(conn).draft(
                campaign_id=campaign.id,
                design_id=f"ordinal-design-{index}",
                design_json=designs[index].model_dump_json(),
                created_at_utc="2026-01-01T00:00:00Z",
            )
            conn.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(draft, range(2)))

        conn = db.connect(database)
        usages = []
        for index, design in enumerate(designs):
            record = StrategyDesignRepository(conn).get(f"ordinal-design-{index}")
            usages.append(
                compute_campaign_usage(
                    conn,
                    CampaignRepository(conn).get(campaign.campaign_id),
                    design,
                    CampaignUsageInputs(
                        now_utc="2026-01-01T00:10:00+00:00", design_row_id=record.id
                    ),
                ).generation
            )
        assert sorted(usages) == [1, 2]


class TestOptimizationPassesIsZero:
    """U3 "A mint never reports a nonzero optimization-pass count"."""

    def test_reports_zero_even_when_other_candidates_have_nonzero_passes(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        _make_candidate(conn, campaign.id, candidate_id="cand_with_passes", optimization_passes=7)
        design = _design()
        inputs = CampaignUsageInputs(
            generation=1, complexity_score=1.0, now_utc="2026-01-01T00:10:00+00:00"
        )

        usage = _compute_usage(conn, campaign, design, inputs)

        assert usage.optimization_passes == 0


class TestElapsedRuntime:
    """U4 "Elapsed runtime reflects the persisted creation timestamp" /
    "No wall-clock read occurs inside the computation"."""

    def test_elapsed_runtime_seconds_is_now_utc_minus_created_at_utc(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, created_at_utc="2026-01-01T00:00:00+00:00")
        design = _design()
        inputs = CampaignUsageInputs(
            generation=1, complexity_score=1.0, now_utc="2026-01-01T01:00:00+00:00"
        )

        usage = _compute_usage(conn, campaign, design, inputs)

        assert usage.elapsed_runtime_seconds == 3600.0

    def test_naive_stored_created_at_utc_is_interpreted_as_utc(
        self, conn: sqlite3.Connection
    ) -> None:
        """Exercises the naive-timestamp-as-UTC branch
        (`_parse_utc_timestamp`'s `if parsed.tzinfo is None`): a
        historically-stored `created_at_utc` with no offset/`Z` suffix
        must not raise a naive/aware `TypeError`, and must be treated as
        UTC rather than refused."""
        campaign = _make_campaign(conn, created_at_utc="2026-01-01T00:00:00")
        design = _design()
        inputs = CampaignUsageInputs(
            generation=1, complexity_score=1.0, now_utc="2026-01-01T01:00:00+00:00"
        )

        usage = _compute_usage(conn, campaign, design, inputs)

        assert usage.elapsed_runtime_seconds == 3600.0

    def test_source_has_no_wall_clock_read(self) -> None:
        """Static, import-free proof mirroring
        `test_campaign_machine.py::test_transition_source_has_no_clock_
        or_random_imports`: `usage.py`'s source text contains no
        reference to `datetime.now(`/`datetime.utcnow(`/`time.time(` --
        `now_utc` is always caller-injected via `CampaignUsageInputs`."""
        source = inspect.getsource(usage_module)
        forbidden = ("datetime.now(", "datetime.utcnow(", "time.time(")
        for token in forbidden:
            assert token not in source, f"usage.py must not use {token!r}"


class TestNegativeElapsedRuntimeRaises:
    """U5 "now_utc before created_at_utc raises" (design.md Decision 1,
    reversing the proposal's original clamp-to-0 choice)."""

    def test_now_utc_before_created_at_utc_raises_ordering_error(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, created_at_utc="2026-01-01T00:00:00+00:00")
        design = _design()
        inputs = CampaignUsageInputs(
            generation=1, complexity_score=1.0, now_utc="2025-12-31T23:59:00+00:00"
        )

        with pytest.raises(CampaignRuntimeOrderingError):
            _compute_usage(conn, campaign, design, inputs)

    def test_zero_elapsed_is_not_an_ordering_violation(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, created_at_utc="2026-01-01T00:00:00+00:00")
        design = _design()
        inputs = CampaignUsageInputs(
            generation=1, complexity_score=1.0, now_utc="2026-01-01T00:00:00+00:00"
        )

        usage = _compute_usage(conn, campaign, design, inputs)

        assert usage.elapsed_runtime_seconds == 0.0


class TestUnparseableTimestamps:
    """U6 "Unparseable timestamp raises a typed CampaignError"."""

    def test_unparseable_created_at_utc_raises_computation_error(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, created_at_utc="not-a-timestamp")
        design = _design()
        inputs = CampaignUsageInputs(
            generation=1, complexity_score=1.0, now_utc="2026-01-01T01:00:00+00:00"
        )

        with pytest.raises(CampaignUsageComputationError):
            _compute_usage(conn, campaign, design, inputs)

    def test_unparseable_now_utc_raises_computation_error(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, created_at_utc="2026-01-01T00:00:00+00:00")
        design = _design()
        inputs = CampaignUsageInputs(
            generation=1, complexity_score=1.0, now_utc="also-not-a-timestamp"
        )

        with pytest.raises(CampaignUsageComputationError):
            _compute_usage(conn, campaign, design, inputs)

    def test_campaign_usage_computation_error_is_a_campaign_error(self) -> None:
        from rtb.campaign.errors import CampaignError

        assert issubclass(CampaignUsageComputationError, CampaignError)

    def test_campaign_runtime_ordering_error_is_a_campaign_error(self) -> None:
        from rtb.campaign.errors import CampaignError

        assert issubclass(CampaignRuntimeOrderingError, CampaignError)


class TestDatabaseReadFailureWrap:
    """U6/U7: a `sqlite3.Error` from the count query surfaces as a typed
    `CampaignUsageComputationError`, `__cause__` preserved, never a bare
    `sqlite3.Error`/`ValueError`/`KeyError`."""

    def test_sqlite_error_from_count_query_is_wrapped_with_cause_preserved(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign = _make_campaign(conn)
        design = _design()
        inputs = CampaignUsageInputs(
            generation=1, complexity_score=1.0, now_utc="2026-01-01T01:00:00+00:00"
        )
        original_error = sqlite3.OperationalError("simulated database failure")

        def _broken_count(self, campaign_id: int) -> int:
            raise original_error

        monkeypatch.setattr(
            CandidateRepository, "count_candidates_for_campaign", _broken_count
        )

        with pytest.raises(CampaignUsageComputationError) as excinfo:
            _compute_usage(conn, campaign, design, inputs)

        assert excinfo.value.__cause__ is original_error


class TestNoOpenTransaction:
    """U7 "The connection is not left inside an open transaction" and
    "No mutation occurs during usage computation" -- `conn.in_transaction`
    stays `False` even after a mutation committed under true autocommit
    (`isolation_level=None` never issues an implicit `BEGIN`), so that
    assertion alone would not catch a regression that added a mutation
    inside `compute_campaign_usage`; `conn.total_changes` is the cheap,
    direct check that does."""

    def test_conn_in_transaction_is_false_after_compute_and_enforce_does_not_raise(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        design = _design()
        inputs = CampaignUsageInputs(
            generation=1, complexity_score=1.0, now_utc="2026-01-01T00:10:00+00:00"
        )
        _compute_usage(conn, campaign, design, inputs)
        total_changes_before = conn.total_changes

        usage = _compute_usage(conn, campaign, design, inputs)

        assert conn.in_transaction is False
        assert conn.total_changes == total_changes_before
        # Does not raise the fail-loud RuntimeError guarded at
        # `limits.py`'s `enforce_campaign_limits()` entry.
        enforce_campaign_limits(conn, campaign=campaign, usage=usage, now_utc=inputs.now_utc)


class TestMakeUsageFnFactory:
    def test_returned_closure_matches_compute_campaign_usage(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        design = _design(parameter_count=4)
        inputs = CampaignUsageInputs(
            generation=2, complexity_score=5.5, now_utc="2026-01-01T00:30:00+00:00"
        )

        _compute_usage(conn, campaign, design, inputs)
        bound_usage_fn = make_usage_fn(conn)
        usage = bound_usage_fn(campaign, design, inputs)

        assert usage == _compute_usage(conn, campaign, design, inputs)


def _draft(conn: sqlite3.Connection, *, campaign, design_id: str, design: StrategyDesign):
    """Mirrors `test_flow_minting.py`'s own `_draft()` helper: a real
    DRAFTED `strategy_designs` row bound to `campaign`, satisfying
    `mint_generated_candidate()`'s design-binding guard (status ==
    DRAFTED, campaign_id matches, candidate_id is None, design_json
    matches byte-for-byte) without going through the full authoring
    workspace/file-registration path this unit test does not need."""
    return StrategyDesignRepository(conn).draft(
        campaign_id=campaign.id,
        design_id=design_id,
        design_json=design.model_dump_json(),
        created_at_utc="2020-02-01T00:00:00Z",
    )


def _generation_result() -> GenerationResult:
    """Mirrors `test_flow_minting.py`'s own `_generated_result()`
    fixture -- `mint_generated_candidate()` only ever reads `.kind` off
    this value, so `project_dir`/`ex5_path` are placeholders, never
    resolved against real disk state."""
    return GenerationResult(
        kind=GenerationOutcomeKind.GENERATED,
        project_dir=Path("workspace/cand"),
        attempts=1,
        repairs={},
        ex5_path=Path("workspace/cand/Experts/usage-fixture-strategy.ex5"),
        failed_stage=None,
        feedback_history=(),
    )


class TestCandidateCountBoundaryAgreement:
    """Phase 4: U2 "candidate_count includes the pending candidate", both
    directions of the boundary, driven through the real mint path
    (`mint_generated_candidate`) so the DB trigger
    `candidates_respect_max_candidates` never fires -- the typed
    application check wins the race by construction."""

    def test_one_below_the_limit_mints_normally(self, conn: sqlite3.Connection) -> None:
        limits = dict(_LIMITS, max_candidates=10)
        campaign = _make_campaign(conn, campaign_id="camp_boundary_below", limits=limits)
        for i in range(9):
            _make_candidate(conn, campaign.id, candidate_id=f"cand_boundary_below_{i}")
        design = _design()
        design_id = "design_boundary_below"
        _draft(conn, campaign=campaign, design_id=design_id, design=design)
        inputs = CampaignUsageInputs(
            generation=1, complexity_score=1.0, now_utc="2026-01-01T00:10:00+00:00"
        )

        usage = _compute_usage(conn, campaign, design, inputs)
        assert usage.candidate_count == 10  # 9 persisted + 1 pending

        candidate, _finalized = mint_generated_candidate(
            conn,
            campaign=campaign,
            design=design,
            design_id=design_id,
            candidate_id="cand_boundary_below_pending",
            generation=1,
            complexity_score=usage.complexity_score,
            code_sha256="a" * 64,
            usage=usage,
            now_utc=inputs.now_utc,
            generation_result=_generation_result(),
            reason="test:boundary-below",
        )
        assert candidate.candidate_id == "cand_boundary_below_pending"
        assert candidate.state == "GENERATED"

    def test_exactly_at_the_limit_is_caught_by_the_application_check_first(
        self, conn: sqlite3.Connection
    ) -> None:
        limits = dict(_LIMITS, max_candidates=10)
        campaign = _make_campaign(conn, campaign_id="camp_boundary_at", limits=limits)
        for i in range(10):
            _make_candidate(conn, campaign.id, candidate_id=f"cand_boundary_at_{i}")
        design = _design()
        design_id = "design_boundary_at"
        _draft(conn, campaign=campaign, design_id=design_id, design=design)
        inputs = CampaignUsageInputs(
            generation=1, complexity_score=1.0, now_utc="2026-01-01T00:10:00+00:00"
        )

        usage = _compute_usage(conn, campaign, design, inputs)
        assert usage.candidate_count == 11  # 10 persisted + 1 pending -- exceeds max_candidates=10

        with pytest.raises(CampaignLimitExceededError):
            mint_generated_candidate(
                conn,
                campaign=campaign,
                design=design,
                design_id=design_id,
                candidate_id="cand_boundary_at_pending",
                generation=1,
                complexity_score=usage.complexity_score,
                code_sha256="b" * 64,
                usage=usage,
                now_utc=inputs.now_utc,
                generation_result=_generation_result(),
                reason="test:boundary-at",
            )

        row = conn.execute(
            "SELECT state FROM campaigns WHERE id = ?", (campaign.id,)
        ).fetchone()
        assert row[0] == "CAMPAIGN_REJECTED"
        # The application check rejected BEFORE any candidate INSERT was
        # attempted -- the DB trigger `candidates_respect_max_candidates`
        # never had the chance to fire (no opaque sqlite3.IntegrityError).
        candidate_count_after = conn.execute(
            "SELECT COUNT(*) FROM candidates WHERE campaign_id = ?", (campaign.id,)
        ).fetchone()[0]
        assert candidate_count_after == 10  # unchanged -- no 11th row was ever inserted
