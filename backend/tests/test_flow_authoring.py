"""Tests for `rtb.flow.authoring` (change `rtb-flow-generation-front`,
Slice 4b-i-a) -- the four pure register/list/read/write authoring
functions, the full write-sandbox RED matrix, and the kernel-integrity-
preserved proof that no escape-write attempt can ever tamper the
audited kernel copy `scaffold_project()` writes.

In-memory `sqlite3` connection (`rtb.storage.db.connect(":memory:")`)
+ `tmp_path` workspace fixtures, mirroring `test_flow_minting.py`'s own
fixture style. `DEFAULT_KERNEL_ROOT` (the real, checked-in
`backend/mql5/kernel/`) is reused unchanged as `kernel_root`, exactly
like `test_flow_generation.py`."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

import rtb.flow.authoring as authoring_module
from rtb.flow.authoring import (
    AuthoringWorkspace,
    ProjectSourceConflictError,
    check_prior_attempts,
    list_project_files,
    read_project_file,
    register_strategy_design,
    write_project_file,
    write_project_file_exclusive,
)
from rtb.flow.errors import (
    CapabilityPolicyError,
    DesignRegistrationError,
    DirectionDeclarationError,
    KernelIntegrityError,
    ProjectFileNotFoundError,
    ProjectLayoutError,
    WorkspacePathError,
)
from rtb.flow.fingerprint import strategy_fingerprint
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.flow.models import (
    AcceptanceExample,
    CapabilityDefinition,
    CapabilityTier,
    Direction,
    EvaluationTiming,
    ExecutionSettings,
    MarketSpec,
    ParameterDefinition,
    ParameterType,
    PositionSizing,
    PositionSizingMode,
    SignalSpec,
    StrategyDesign,
    StrategyRequest,
)
from rtb.flow.workspace_paths import _check_no_symlink_ancestor
from rtb.requests import (
    ResearchExecutionMode,
    ResearchRequestRepository,
    ResearchRequestStage,
    advance_research_request,
    submit_research_request,
)
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.strategy_designs import StrategyDesignRecord, StrategyDesignRepository


def _ready_request_for_design(
    conn: sqlite3.Connection, *, campaign_id: int, design: StrategyDesign, key: str
) -> str:
    repository = ResearchRequestRepository(conn)
    request = StrategyRequest(
        symbol=design.market.symbol,
        timeframe=design.market.timeframe,
        directions=frozenset({Direction.LONG}),
        reference_capital=10_000,
        position_sizing=design.risk,
        execution=design.execution,
        logic="Use the exact typed design supplied by the terminal agent.",
    )
    record = submit_research_request(
        repository,
        campaign_id=campaign_id,
        instruction="Build the supplied strategy",
        mode=ResearchExecutionMode.STAGED,
        request=request,
        design=design,
        assumptions=(),
        ambiguities=(),
        idempotency_key=f"submit-{key}",
        now_utc="2026-08-14T00:00:00Z",
    )
    return advance_research_request(
        repository,
        campaign_id=campaign_id,
        request_id=record.request_id,
        design=design,
        idempotency_key=f"advance-{key}",
        now_utc="2026-08-14T00:00:01Z",
    ).request_id

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

_KERNEL_FILENAMES = (
    "StrategyContext.mqh",
    "PositionOwnership.mqh",
    "RiskSizing.mqh",
    "TradeManagement.mqh",
    "SignalLogger.mqh",
)


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_authoring"):
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _parameter(name: str = "FastPeriod", **overrides: object) -> ParameterDefinition:
    fields: dict[str, object] = dict(
        name=name,
        type=ParameterType.INT,
        default=10,
        minimum=2,
        maximum=50,
        step=1,
        optimizable=True,
    )
    fields.update(overrides)
    return ParameterDefinition(**fields)


def _design(
    *,
    strategy_id: str = "authoring-design-01",
    sensitive: bool = False,
    # DEFAULT `(Direction.LONG,)`, and that is a fact about THIS fixture
    # rather than a convenience: it states a LONG-ONLY strategy in its own
    # fields -- `behavior="Buys on RSI oversold cross."`, its single
    # `acceptance_examples` entry reads `expect="opens long"`, and the
    # authoring intent this module registers against
    # (`_ready_request_for_design()`) declares
    # `directions=frozenset({Direction.LONG})`. Only because all three say
    # LONG may a design built from this fixture be admitted as LONG.
    # `None` stays accepted and is passed EXPLICITLY by the legacy/null
    # tests below; SHORT or BOTH are explicit overrides.
    declared_directions: tuple[Direction, ...] | None = (Direction.LONG,),
) -> StrategyDesign:
    capabilities = (
        (CapabilityDefinition(name="WebRequest", tier=CapabilityTier.SENSITIVE, rationale="x"),)
        if sensitive
        else ()
    )
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        # Defaults to LONG because this fixture's own fields -- and the
        # authoring request it is registered with -- declare LONG (see the
        # parameter comment above). An explicit `None` still builds the
        # historical/undeclared shape, and SHORT/BOTH are passed as
        # overrides rather than inherited from here.
        declared_directions=declared_directions,
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Buys on RSI oversold cross.",
        signals=SignalSpec(entry_description="RSI(14) < 30", exit_description="RSI(14) > 70"),
        # B3 (cross-agent Judgment Day round 1, design.md § "B3",
        # tasks.md 2.2): a `fixed_cash_risk` design must declare at
        # least one of `min_lot`/`max_lot` -- UPDATED here (this helper
        # used to declare neither) so this module's tests keep
        # constructing a genuinely VALID design.
        risk=PositionSizing(
            mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0, max_lot=1.0
        ),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=capabilities,
        parameters=(_parameter(),),
        assumptions=("spread < 2 pips",),
        acceptance_examples=(
            AcceptanceExample(example_id="ex1", given="RSI drops below 30", expect="opens long"),
        ),
    )


def _workspace(
    conn: sqlite3.Connection, tmp_path: Path, *, kernel_root: Path = DEFAULT_KERNEL_ROOT
) -> AuthoringWorkspace:
    return AuthoringWorkspace(
        conn=conn, workspace_root=tmp_path / "generation", kernel_root=kernel_root
    )


def _register(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    design: StrategyDesign | None = None,
    design_id: str = "design-authoring-01",
    campaign=None,
    created_at_utc: str = "2020-02-01T00:00:00Z",
):
    if campaign is None:
        campaign = _make_campaign(conn)
    if design is None:
        design = _design(strategy_id=design_id)
    workspace = _workspace(conn, tmp_path)
    result = register_strategy_design(
        workspace,
        design=design,
        design_id=design_id,
        campaign_id=campaign.id,
        created_at_utc=created_at_utc,
    )
    return workspace, campaign, design, result


def _draft_legacy_design_row(
    conn: sqlite3.Connection,
    *,
    campaign_id: int,
    design_id: str,
    design: StrategyDesign | None = None,
    created_at_utc: str = "2020-02-01T00:00:00Z",
) -> StrategyDesignRecord:
    """Draft a `strategy_designs` row EXACTLY as a pre-T4a registration did.

    T4a (feature `rtbmt5-001-pivot-r2-verification`) turned an absent
    `declared_directions` into a REFUSAL at `register_strategy_design()`,
    so that entry point can no longer produce the undeclared rows every
    existing database already holds. Those rows must stay constructible
    and readable forever (R2-B), and pinning that is what this helper is
    for.

    It is neither raw SQL nor a bypass of the repository layer:
    `StrategyDesignRepository.draft()` is the very same sanctioned write
    `register_strategy_design()` performs -- reached directly because the
    LEGACY shape it writes is now exactly what the ADMISSION path must
    refuse. The design is serialized exactly as constructed, so an
    undeclared `None` persists as `"declared_directions": null` (the
    shape `test_a_document_written_before_the_field_existed_still_reads_
    back` rewrites into the even older key-absent bytes).
    """
    if design is None:
        design = _design(strategy_id=design_id, declared_directions=None)
    return StrategyDesignRepository(conn).draft(
        campaign_id=campaign_id,
        design_id=design_id,
        design_json=design.model_dump_json(),
        created_at_utc=created_at_utc,
        fingerprint=strategy_fingerprint(design),
    )


def _kernel_hashes() -> dict[str, str]:
    return {
        filename: hashlib.sha256((DEFAULT_KERNEL_ROOT / filename).read_bytes()).hexdigest()
        for filename in _KERNEL_FILENAMES
    }


def _project_kernel_hashes(project_dir: Path) -> dict[str, str]:
    include_dir = project_dir / "Include" / "RTB"
    return {
        filename: hashlib.sha256((include_dir / filename).read_bytes()).hexdigest()
        for filename in _KERNEL_FILENAMES
    }


class TestRegisterHappyPath:
    def test_register_creates_drafted_row_and_scaffolds_workspace(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, campaign, design, result = _register(conn, tmp_path, design_id="design-happy-01")

        assert result["design_id"] == "design-happy-01"
        assert result["status"] == "DRAFTED"

        record = StrategyDesignRepository(conn).get("design-happy-01")
        assert record is not None
        assert record.status == "DRAFTED"
        assert record.campaign_id == campaign.id
        assert record.design_json == design.model_dump_json()

        project_dir = Path(result["workspace_dir"])
        assert project_dir == tmp_path / "generation" / "design-happy-01"
        assert (project_dir / "Experts").is_dir()
        assert _project_kernel_hashes(project_dir) == _kernel_hashes()


class TestRegisterInvalidDesign:
    def test_sensitive_capability_raises_and_drafts_nothing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn)
        design = _design(strategy_id="design-invalid-01", sensitive=True)
        workspace = _workspace(conn, tmp_path)

        with pytest.raises(CapabilityPolicyError):
            register_strategy_design(
                workspace,
                design=design,
                design_id="design-invalid-01",
                campaign_id=campaign.id,
                created_at_utc="2020-02-01T00:00:00Z",
            )

        assert StrategyDesignRepository(conn).get("design-invalid-01") is None
        assert not (tmp_path / "generation" / "design-invalid-01").exists()


class TestRegisterOrderingAndCleanup:
    def test_duplicate_design_id_raises_and_leaves_no_second_row(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, campaign, _design_obj, _result = _register(
            conn, tmp_path, design_id="design-dup-01"
        )

        with pytest.raises(DesignRegistrationError):
            register_strategy_design(
                workspace,
                design=_design(strategy_id="design-dup-01"),
                design_id="design-dup-01",
                campaign_id=campaign.id,
                created_at_utc="2020-02-02T00:00:00Z",
            )

        row_count = conn.execute(
            "SELECT COUNT(*) FROM strategy_designs WHERE design_id = ?", ("design-dup-01",)
        ).fetchone()[0]
        assert row_count == 1

    def test_duplicate_register_after_write_raises_and_preserves_authored_content(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-dup-preserve-01"
        )
        write_project_file(
            workspace,
            design_id="design-dup-preserve-01",
            relpath="d1.mq5",
            content="// authored content, must survive a retry",
        )
        project_dir = Path(result["workspace_dir"])
        authored_file = project_dir / "Experts" / "d1.mq5"
        assert authored_file.read_text(encoding="utf-8") == (
            "// authored content, must survive a retry"
        )

        with pytest.raises(DesignRegistrationError):
            register_strategy_design(
                workspace,
                design=_design(strategy_id="design-dup-preserve-01"),
                design_id="design-dup-preserve-01",
                campaign_id=campaign.id,
                created_at_utc="2020-02-02T00:00:00Z",
            )

        assert authored_file.is_file()
        assert authored_file.read_text(encoding="utf-8") == (
            "// authored content, must survive a retry"
        )

    def test_bad_kernel_root_raises_kernel_integrity_error_and_drafts_nothing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn)
        design = _design(strategy_id="design-badkernel-01")
        workspace = _workspace(conn, tmp_path, kernel_root=tmp_path / "no_such_kernel")

        with pytest.raises(KernelIntegrityError):
            register_strategy_design(
                workspace,
                design=design,
                design_id="design-badkernel-01",
                campaign_id=campaign.id,
                created_at_utc="2020-02-01T00:00:00Z",
            )

        assert StrategyDesignRepository(conn).get("design-badkernel-01") is None

    def test_inactive_campaign_raises_design_registration_error_and_drafts_nothing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_authoring_inactive")
        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()
        design = _design(strategy_id="design-inactive-01")
        workspace = _workspace(conn, tmp_path)

        with pytest.raises(DesignRegistrationError):
            register_strategy_design(
                workspace,
                design=design,
                design_id="design-inactive-01",
                campaign_id=campaign.id,
                created_at_utc="2020-02-01T00:00:00Z",
            )

        assert StrategyDesignRepository(conn).get("design-inactive-01") is None


class TestRequestAttribution:
    def test_registration_atomically_binds_the_exact_ready_request(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp-request-attribution")
        design = _design(strategy_id="request-attribution-strategy")
        request_id = _ready_request_for_design(
            conn, campaign_id=campaign.id, design=design, key="attribution"
        )

        result = register_strategy_design(
            _workspace(conn, tmp_path),
            design=design,
            design_id="design-request-attribution",
            campaign_id=campaign.id,
            request_id=request_id,
            created_at_utc="2026-08-14T00:00:02Z",
        )

        assert result["request_id"] == request_id
        record = ResearchRequestRepository(conn).get(request_id)
        assert record.stage is ResearchRequestStage.READY_FOR_AUTHORING
        assert record.design_id == "design-request-attribution"

    def test_design_mismatch_rolls_back_both_registration_and_attribution(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp-request-mismatch")
        submitted = _design(strategy_id="request-submitted-strategy")
        request_id = _ready_request_for_design(
            conn, campaign_id=campaign.id, design=submitted, key="mismatch"
        )

        with pytest.raises(DesignRegistrationError, match="immutable strategy design"):
            register_strategy_design(
                _workspace(conn, tmp_path),
                design=_design(strategy_id="request-different-strategy"),
                design_id="design-request-mismatch",
                campaign_id=campaign.id,
                request_id=request_id,
                created_at_utc="2026-08-14T00:00:02Z",
            )

        assert StrategyDesignRepository(conn).get("design-request-mismatch") is None
        assert ResearchRequestRepository(conn).get(request_id).design_id is None

    def test_legacy_registration_preserves_absent_attribution_and_response_shape(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp-request-legacy")
        result = register_strategy_design(
            _workspace(conn, tmp_path),
            design=_design(strategy_id="request-legacy-strategy"),
            design_id="design-request-legacy",
            campaign_id=campaign.id,
            created_at_utc="2026-08-14T00:00:02Z",
        )
        assert "request_id" not in result

    def test_concurrent_incompatible_attribution_has_one_database_winner(
        self, tmp_path: Path
    ) -> None:
        rtb_db_path = tmp_path / "attribution-race.db"
        setup = db.connect(rtb_db_path)
        campaign = _make_campaign(setup, campaign_id="camp-request-race")
        design = _design(strategy_id="request-race-strategy")
        request_id = _ready_request_for_design(
            setup, campaign_id=campaign.id, design=design, key="race"
        )
        setup.close()

        def attempt(design_id: str) -> str:
            conn = db.connect(rtb_db_path)
            try:
                register_strategy_design(
                    _workspace(conn, tmp_path),
                    design=design,
                    design_id=design_id,
                    campaign_id=campaign.id,
                    request_id=request_id,
                    created_at_utc="2026-08-14T00:00:02Z",
                )
                return "committed"
            except DesignRegistrationError:
                return "refused"
            finally:
                conn.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(
                pool.map(attempt, ("design-request-race-a", "design-request-race-b"))
            )
        assert sorted(outcomes) == ["committed", "refused"]

        verify = db.connect(rtb_db_path)
        try:
            attributed = ResearchRequestRepository(verify).get(request_id).design_id
            assert attributed in {"design-request-race-a", "design-request-race-b"}
            assert (
                verify.execute(
                    "SELECT COUNT(*) FROM strategy_designs WHERE campaign_id=?",
                    (campaign.id,),
                ).fetchone()[0]
                == 1
            )
        finally:
            verify.close()


class TestRegisterPriorAttempts:
    """`register_strategy_design`'s `prior_attempts` (change
    `rtb-flow-generation-front`, Slice 5, design-slice5.md § 6.1) --
    advisory only; registration succeeds regardless of matches."""

    def test_first_registration_has_no_prior_attempts(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _workspace_obj, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-prior-first"
        )

        assert result["prior_attempts"] == []

    def test_repeat_fingerprint_registration_surfaces_the_prior_attempt(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        # Same structural shape (market/execution/risk/capabilities/
        # parameters), different design_id/strategy_id -- same
        # fingerprint (structural, not textual).
        workspace, campaign, _design_obj, first_result = _register(
            conn, tmp_path, design_id="design-prior-a"
        )

        second_result = register_strategy_design(
            workspace,
            design=_design(strategy_id="design-prior-b"),
            design_id="design-prior-b",
            campaign_id=campaign.id,
            created_at_utc="2020-02-02T00:00:00Z",
        )

        assert first_result["prior_attempts"] == []
        assert len(second_result["prior_attempts"]) == 1
        assert second_result["prior_attempts"][0]["design_id"] == "design-prior-a"
        assert second_result["prior_attempts"][0]["generation_outcome"] == "DRAFTED"

    def test_own_row_never_appears_in_its_own_prior_attempts(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _workspace_obj, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-prior-self"
        )

        assert result["prior_attempts"] == []

    def test_registration_succeeds_regardless_of_prior_matches(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, campaign, _design_obj, _first = _register(
            conn, tmp_path, design_id="design-prior-succeed-a"
        )

        second_result = register_strategy_design(
            workspace,
            design=_design(strategy_id="design-prior-succeed-b"),
            design_id="design-prior-succeed-b",
            campaign_id=campaign.id,
            created_at_utc="2020-02-02T00:00:00Z",
        )

        assert second_result["status"] == "DRAFTED"
        assert len(second_result["prior_attempts"]) == 1


class TestCheckPriorAttempts:
    """Pure `check_prior_attempts()` (design-slice5.md § 6.2) -- never
    writes, never raises on a match, shape-only (accepts a
    policy-invalid design)."""

    def test_returns_fingerprint_and_empty_prior_attempts_when_no_match(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace = _workspace(conn, tmp_path)
        design = _design(strategy_id="design-check-no-match")

        result = check_prior_attempts(workspace, design=design)

        assert result["fingerprint"] == strategy_fingerprint(design)
        assert result["prior_attempts"] == []

    def test_the_family_memory_contract_is_pinned_key_by_key(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The payload an LLM parses, asserted POSITIVELY.

        Every other test of this tool checks `fingerprint` and
        `prior_attempts`, and the only `family_memory` test anywhere is a
        NEGATIVE one asserting a value is absent -- which passes harder
        as fields are removed. So deleting `reached_optimization`,
        `declared_grid_points` or the campaign window from
        `_family_memory_payload()` left the whole suite green while
        silently breaking the contract the MCP tool description
        advertises.

        Keys, not values: what a consumer depends on is that the field
        EXISTS and is spelled this way. The values are covered by
        `test_storage_attempt_memory.py` against a real database."""
        workspace = _workspace(conn, tmp_path)
        design = _design(strategy_id="design-check-contract")

        memory = check_prior_attempts(workspace, design=design)["family_memory"]

        assert isinstance(memory, dict)
        assert set(memory) == {
            "prior_trial_count",
            "trial_count_for_deflation",
            "approved_count",
            "rejected_count",
            "generation_failed_count",
            "unfinished_count",
            "measured_count",
            "is_saturated",
            "declared_axis_names",
            "swept_axis_names",
            "attempts",
        }
        assert memory["prior_trial_count"] == 0
        # The run being assessed is itself a draw from the search, so a
        # never-seen family still deflates against one trial.
        assert memory["trial_count_for_deflation"] == 1
        assert memory["attempts"] == []

    def test_the_per_attempt_contract_is_pinned_too(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The half the test above CANNOT reach, and a reviewer caught
        that it did not.

        That test asserts the top-level key set against an EMPTY
        `attempts` list, so every per-attempt key -- `reached_optimization`,
        `declared_grid_points`, `optimization_passes`, the campaign
        window -- stayed deletable with the whole suite green, which is
        exactly the gap its own docstring claimed to close. This one
        registers a design and then queries the same fingerprint, so
        there is a real attempt to inspect."""
        workspace, _campaign, design, _result = _register(
            conn, tmp_path, design_id="design-per-attempt"
        )

        memory = check_prior_attempts(workspace, design=design)["family_memory"]
        attempts = memory["attempts"]
        assert isinstance(attempts, list) and len(attempts) == 1
        assert set(attempts[0]) == {
            "design_id",
            "campaign_id",
            "campaign_train_start_utc",
            "campaign_train_end_utc",
            "generation_outcome",
            "failure_stage",
            "candidate_id",
            "candidate_state",
            "rejected_from_state",
            "rejected_at_stage",
            "reached_optimization",
            "optimization_passes",
            "declared_grid_points",
            "recorded_at",
            "declared_axes",
        }
        assert memory["prior_trial_count"] == 1
        assert memory["measured_count"] == 0
        # Drafted and never driven: the question does not apply.
        assert attempts[0]["reached_optimization"] is None
        assert attempts[0]["declared_grid_points"] is None

    def test_the_family_memory_names_no_measurement_key(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """A key-level guard on the payload itself, beside the
        source-level scan in `test_storage_attempt_memory.py`. A field
        added to `_family_memory_payload()` that merely SOUNDS like a
        result trips this before anyone has to reason about the query
        behind it."""
        workspace = _workspace(conn, tmp_path)
        memory = check_prior_attempts(
            workspace, design=_design(strategy_id="design-check-no-metrics")
        )["family_memory"]

        forbidden = (
            "profit", "drawdown", "sharpe", "factor", "net", "score",
            "best", "params", "metric", "oos", "out_of_sample", "expectancy",
        )
        keys = " ".join(memory).lower()
        for word in forbidden:
            assert word not in keys, f"family_memory names a measurement-like key: {word!r}"

    def test_never_writes_to_the_database_or_filesystem(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace = _workspace(conn, tmp_path)
        design = _design(strategy_id="design-check-no-write")

        check_prior_attempts(workspace, design=design)

        assert conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0] == 0
        assert not (tmp_path / "generation" / "design-check-no-write").exists()

    def test_surfaces_a_prior_registration_without_registering_a_new_one(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, design, _result = _register(
            conn, tmp_path, design_id="design-check-match"
        )

        result = check_prior_attempts(workspace, design=design)

        assert len(result["prior_attempts"]) == 1
        assert result["prior_attempts"][0]["design_id"] == "design-check-match"
        row_count = conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0]
        assert row_count == 1

    def test_accepts_a_shape_valid_but_policy_invalid_design(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace = _workspace(conn, tmp_path)
        design = _design(strategy_id="design-check-policy-invalid", sensitive=True)

        result = check_prior_attempts(workspace, design=design)

        assert result["fingerprint"] == strategy_fingerprint(design)
        assert result["prior_attempts"] == []


class TestCheckPriorAttemptsDescription:
    def test_the_description_distinguishes_fixed_plan_breadth_from_unknown_optimization(
        self,
    ) -> None:
        """Known zero-axis optimization is one point; unreached work stays unknown."""
        from rtb.mcp.authoring import _CHECK_TOOL

        description = _CHECK_TOOL.description
        assert "known one-point fixed plan" in description
        assert "unknown or unreached" in description


class TestListAndReadHappyPath:
    def test_list_and_read_observe_scaffolded_files(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-listread-01"
        )

        listing = list_project_files(workspace, design_id="design-listread-01")
        assert "params.json" in listing["files"]
        assert "strategy_design.json" in listing["files"]
        assert "manifest.json" in listing["files"]
        assert "Include/RTB/StrategyContext.mqh" in listing["files"]

        read_result = read_project_file(
            workspace, design_id="design-listread-01", relpath="params.json"
        )
        assert read_result["relpath"] == "params.json"
        project_dir = Path(result["workspace_dir"])
        assert read_result["content"] == (project_dir / "params.json").read_text(encoding="utf-8")

    def test_read_missing_relpath_raises_project_file_not_found_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design_obj, _result = _register(
            conn, tmp_path, design_id="design-listread-02"
        )

        with pytest.raises(ProjectFileNotFoundError):
            read_project_file(
                workspace, design_id="design-listread-02", relpath="does_not_exist.json"
            )

    def test_read_missing_workspace_raises_project_file_not_found_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace = _workspace(conn, tmp_path)

        with pytest.raises(ProjectFileNotFoundError):
            read_project_file(workspace, design_id="design-never-registered", relpath="x.txt")

    def test_list_missing_workspace_raises_project_file_not_found_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace = _workspace(conn, tmp_path)

        with pytest.raises(ProjectFileNotFoundError):
            list_project_files(workspace, design_id="design-never-registered")


class TestWriteSandboxRedMatrix:
    """The full write-sandbox RED matrix (design-slice4b-i.md § "Write
    sandbox (RED)")."""

    def test_traversal_relpath_raises_workspace_path_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-write-traversal"
        )

        with pytest.raises(WorkspacePathError):
            write_project_file(
                workspace,
                design_id="design-write-traversal",
                relpath="../../evil.txt",
                content="// entry/exit logic",
            )

        project_dir = Path(result["workspace_dir"])
        assert not (project_dir.parent / "evil.txt").exists()
        assert not (tmp_path / "evil.txt").exists()

    def test_absolute_posix_relpath_raises_workspace_path_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design_obj, _result = _register(
            conn, tmp_path, design_id="design-write-absolute"
        )

        with pytest.raises(WorkspacePathError):
            write_project_file(
                workspace,
                design_id="design-write-absolute",
                relpath="/etc/passwd",
                content="// entry/exit logic",
            )

    def test_drive_qualified_relpath_raises_workspace_path_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design_obj, _result = _register(
            conn, tmp_path, design_id="design-write-drive"
        )

        with pytest.raises(WorkspacePathError):
            write_project_file(
                workspace,
                design_id="design-write-drive",
                relpath="C:/Windows/x",
                content="// entry/exit logic",
            )

    def test_sibling_design_escape_raises_workspace_path_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, campaign, _design_obj, _result = _register(
            conn, tmp_path, design_id="design-write-sibling-a"
        )
        register_strategy_design(
            workspace,
            design=_design(strategy_id="design-write-sibling-b"),
            design_id="design-write-sibling-b",
            campaign_id=campaign.id,
            created_at_utc="2020-02-01T00:00:00Z",
        )

        with pytest.raises(WorkspacePathError):
            write_project_file(
                workspace,
                design_id="design-write-sibling-a",
                relpath="../design-write-sibling-b/Experts/x.mq5",
                content="// entry/exit logic",
            )

        sibling_experts = tmp_path / "generation" / "design-write-sibling-b" / "Experts"
        assert list(sibling_experts.iterdir()) == []

    def test_kernel_escape_raises_workspace_path_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-write-kernel-escape"
        )

        with pytest.raises(WorkspacePathError):
            write_project_file(
                workspace,
                design_id="design-write-kernel-escape",
                relpath="../Include/RTB/StrategyContext.mqh",
                content="// tampered",
            )

        project_dir = Path(result["workspace_dir"])
        original = (DEFAULT_KERNEL_ROOT / "StrategyContext.mqh").read_bytes()
        assert (project_dir / "Include" / "RTB" / "StrategyContext.mqh").read_bytes() == original

    def test_symlink_escape_raises_workspace_path_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The escape is now staged at the LEAF, not through a linked
        subdirectory. This test used to write `escape_link/evil.mq5`
        through a symlinked directory inside `Experts/`; since the
        unreachable-write fix (step 4b) `write_project_file` refuses any
        `relpath` with a directory component before any path built from
        THAT `relpath` is joined, stat'd, mkdir'd, or written -- steps
        1-3 have already touched the filesystem resolving `design_root`/
        `write_base` by this point, so that spelling would now be
        refused by the cheap shape layer and this test would prove
        nothing about the escape it is named for. The escape guard
        itself is UNCHANGED and still reachable at the only position a
        bare filename can occupy: `target` itself being the link.

        Which guard fires, stated precisely rather than assumed: step
        5's realpath-CONTAINMENT check, not step 6's symlink check --
        the link resolves OUTSIDE the write base, and containment runs
        first. That was already true of the nested spelling this test
        used to carry, so no coverage is lost here; step 6's own,
        complementary case (a link resolving INSIDE the base) is what
        `test_junction_target_raises_before_any_write` below pins."""
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-write-symlink"
        )
        project_dir = Path(result["workspace_dir"])
        experts_dir = project_dir / "Experts"
        outside_dir = tmp_path / "outside_symlink_target"
        outside_dir.mkdir()
        link_path = experts_dir / "evil.mq5"

        try:
            os.symlink(str(outside_dir / "evil.mq5"), str(link_path))
        except (OSError, NotImplementedError) as exc:
            pytest.skip(f"symlink creation requires elevated privilege on this host: {exc}")

        with pytest.raises(WorkspacePathError, match="outside the design's own write base"):
            write_project_file(
                workspace,
                design_id="design-write-symlink",
                relpath="evil.mq5",
                content="// entry/exit logic",
            )

        assert not (outside_dir / "evil.mq5").exists()

    def test_dangling_experts_symlink_raises_before_any_write(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-write-dangling-experts"
        )
        experts_dir = Path(result["workspace_dir"]) / "Experts"
        dangling_target = tmp_path / "missing-experts-target"
        experts_dir.rmdir()
        try:
            experts_dir.symlink_to(dangling_target, target_is_directory=True)
        except OSError as exc:
            pytest.skip(f"symlink unavailable: {exc}")

        # D4 (design.md § "C3 reuses the existing shared helper"):
        # `_check_no_symlink_ancestor()` moved from `rtb.flow.authoring`
        # into the shared `rtb.flow.workspace_paths` module so
        # `rtb.flow.generation`'s own C3 fix can reuse the SAME
        # implementation -- its refusal message is now generic across
        # every caller (write/read/scaffold), not phrased "write"-only.
        # The raised type and the refusal itself are UNCHANGED.
        with pytest.raises(WorkspacePathError, match="refusing to traverse symlinked base"):
            write_project_file(
                workspace,
                design_id="design-write-dangling-experts",
                relpath="MyEA.mq5",
                content="// must not be written",
            )

        assert not dangling_target.exists()

    def test_dangling_ancestor_symlink_raises_before_any_write(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """R2-D (WARNING, design-round2.md § R2-D): `_check_no_symlink_
        ancestor()`'s loop used to test `current.exists()` BEFORE
        `islink()` -- but `Path.exists()` FOLLOWS a symlink, so a
        DANGLING intermediate ancestor (its target does not currently
        exist) made `exists()` return `False` and short-circuited the
        link test entirely, silently passing through the exact TOCTOU
        case `_check_no_symlink_ancestor` exists to catch: a symlink
        that currently resolves to a NONEXISTENT path INSIDE the write
        base (so the realpath-containment check does not object either)
        could be swapped, after this check ran, to point somewhere
        dangerous. Reproduced here with an ancestor COMPONENT (not the
        write base itself, which `test_dangling_experts_symlink_raises_
        before_any_write` above already covers via a DIFFERENT, always-
        correct check).

        REACHABILITY CORRECTION (unreachable-write fix, step 4b): the
        ancestor BRANCH of `_check_no_symlink_ancestor()` is no longer
        reachable through `write_project_file()` at all. A bare filename
        -- now the only shape that function accepts -- has no
        intermediate component between `write_base` and `target`, so the
        loop body never executes on this path. The guard is NOT weakened
        and NOT removed: it is unchanged in
        `rtb.flow.workspace_paths`, still called with genuinely nested
        paths by `rtb.flow.verification` (`Experts/<id>.mq5`/`.ex5` under
        `design_root`) and `rtb.flow.generation`. So this test now pins
        BOTH halves explicitly -- the R2-D property directly on the
        shared helper (where it still runs), and the fact that the
        write path refuses the nested spelling strictly EARLIER, before
        any path built from THIS `relpath` is stat'd, joined, or written
        (steps 1-3's own filesystem access resolving `design_root`/
        `write_base` has already happened by then)."""
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-write-dangling-ancestor"
        )
        experts_dir = Path(result["workspace_dir"]) / "Experts"
        dangling_target = experts_dir / "not-yet-created"
        link_path = experts_dir / "linked_subdir"
        try:
            link_path.symlink_to(dangling_target, target_is_directory=True)
        except OSError as exc:
            pytest.skip(f"symlink unavailable: {exc}")

        # Half 1: the R2-D property itself, on the helper that still runs
        # it -- a DANGLING intermediate link must be refused even though
        # `Path.exists()` reports `False` for it.
        with pytest.raises(WorkspacePathError, match="symlink ancestor"):
            _check_no_symlink_ancestor(
                link_path / "evil.mq5", base=experts_dir, error_type=WorkspacePathError
            )

        # Half 2: through `write_project_file`, the nested spelling is
        # refused by step 4b first -- a stricter refusal, and one that
        # fires before any path built from THIS relpath is stat'd,
        # joined, or written (steps 1-3 have already resolved
        # design_root/write_base by this point, so the filesystem is
        # not untouched -- only relpath's own target is).
        with pytest.raises(WorkspacePathError, match="bare filename"):
            write_project_file(
                workspace,
                design_id="design-write-dangling-ancestor",
                relpath="linked_subdir/evil.mq5",
                content="// must not be written",
            )

        assert not dangling_target.exists()

    def test_junction_target_raises_before_any_write(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """R2-D (WARNING, design-round2.md § R2-D): a Windows junction
        redirects a directory exactly like a symlink but is blind to
        `Path.is_symlink()`/`os.path.islink()` -- `os.path.isjunction()`
        is the correct API. Deliberately NOT skipped on Windows (the
        project's actual deployment platform, where this matters, and
        where `mklink /J` needs no elevated privilege); only skipped
        where the platform genuinely has no junction concept at all.

        Renamed from `..._junction_ancestor_...` and restaged for TWO
        reasons, both corrections rather than cosmetics.

        First, reachability: since the unreachable-write fix (step 4b) a
        bare filename is the only shape `write_project_file` accepts, so
        no junction can sit on an ANCESTOR component of a write target
        any more. `mklink /J` happily names a junction `evil.mq5` -- an
        extension is not a file/directory distinction on Windows -- so
        the leaf position is where it now goes.

        Second, and this one applied to the old test too: the junction
        used to point OUTSIDE the write base, which meant step 5's
        realpath-containment check refused it first and step 6's
        `_is_symlink_or_junction()` never ran at all -- the test's R2-D
        claim was not actually being exercised. The junction now resolves
        INSIDE the write base, which is precisely the complementary case
        step 6 exists for (containment has no objection; the link is
        still refused because its target could be swapped later). That
        makes this the first test in this file to genuinely exercise the
        `islink()`-is-blind-to-junctions property on the write path."""
        if os.name != "nt":
            pytest.skip("directory junctions are a Windows-only construct")

        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-write-junction"
        )
        project_dir = Path(result["workspace_dir"])
        experts_dir = project_dir / "Experts"
        inside_dir = experts_dir / "junction_target"
        inside_dir.mkdir()
        junction_path = experts_dir / "evil.mq5"

        completed = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junction_path), str(inside_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            pytest.skip(f"junction creation unavailable: {completed.stderr or completed.stdout}")

        # `os.path.islink()` is blind to it -- the whole point of R2-D.
        assert not os.path.islink(str(junction_path))

        with pytest.raises(WorkspacePathError, match="symlink target"):
            write_project_file(
                workspace,
                design_id="design-write-junction",
                relpath="evil.mq5",
                content="// must not be written",
            )

        assert list(inside_dir.iterdir()) == []

    def test_happy_write_creates_file_observable_by_read_and_list(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-write-happy"
        )

        write_result = write_project_file(
            workspace,
            design_id="design-write-happy",
            relpath="MyEA.mq5",
            content="// entry/exit logic",
        )

        assert write_result["relpath"] == "MyEA.mq5"
        assert write_result["bytes_written"] == len(b"// entry/exit logic")

        project_dir = Path(result["workspace_dir"])
        assert (project_dir / "Experts" / "MyEA.mq5").read_text(
            encoding="utf-8"
        ) == "// entry/exit logic"

        listing = list_project_files(workspace, design_id="design-write-happy")
        assert "Experts/MyEA.mq5" in listing["files"]

        read_result = read_project_file(
            workspace, design_id="design-write-happy", relpath="Experts/MyEA.mq5"
        )
        assert read_result["content"] == "// entry/exit logic"

    def test_write_against_generated_design_raises_design_registration_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, campaign, _design_obj, _result = _register(
            conn, tmp_path, design_id="design-write-generated"
        )
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand-write-generated",
            params_json="{}",
            generation=1,
            parameter_count=1,
            complexity_score=1.0,
            created_at_utc="2020-02-02T00:00:00Z",
        )
        # Advance out of IDEA first: migration 016 refuses a design bound
        # to a still-IDEA candidate, and the real mint advances before
        # binding.
        conn.execute("UPDATE candidates SET state = 'GENERATED' WHERE id = ?", (candidate.id,))
        conn.commit()
        StrategyDesignRepository(conn).finalize_generated(
            design_id="design-write-generated",
            candidate_id=candidate.id,
            code_sha256="a" * 64,
            finalized_at_utc="2020-02-02T00:00:00Z",
        )

        with pytest.raises(DesignRegistrationError):
            write_project_file(
                workspace,
                design_id="design-write-generated",
                relpath="MyEA.mq5",
                content="// entry/exit logic",
            )

    def test_write_against_generation_failed_design_raises_design_registration_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design_obj, _result = _register(
            conn, tmp_path, design_id="design-write-failed"
        )
        StrategyDesignRepository(conn).finalize_failed(
            design_id="design-write-failed",
            failure_stage="compile",
            finalized_at_utc="2020-02-02T00:00:00Z",
        )

        with pytest.raises(DesignRegistrationError):
            write_project_file(
                workspace,
                design_id="design-write-failed",
                relpath="MyEA.mq5",
                content="// entry/exit logic",
            )

    def test_empty_relpath_raises_workspace_path_error_and_writes_nothing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-write-empty-relpath"
        )
        project_dir = Path(result["workspace_dir"])
        before_listing = set(
            list_project_files(workspace, design_id="design-write-empty-relpath")["files"]
        )

        with pytest.raises(WorkspacePathError):
            write_project_file(
                workspace,
                design_id="design-write-empty-relpath",
                relpath="",
                content="// entry/exit logic",
            )

        assert (project_dir / "Experts").is_dir()
        after_listing = set(
            list_project_files(workspace, design_id="design-write-empty-relpath")["files"]
        )
        assert after_listing == before_listing

    def test_dot_relpath_raises_workspace_path_error_and_writes_nothing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-write-dot-relpath"
        )
        project_dir = Path(result["workspace_dir"])
        before_listing = set(
            list_project_files(workspace, design_id="design-write-dot-relpath")["files"]
        )

        with pytest.raises(WorkspacePathError):
            write_project_file(
                workspace,
                design_id="design-write-dot-relpath",
                relpath=".",
                content="// entry/exit logic",
            )

        assert (project_dir / "Experts").is_dir()
        after_listing = set(
            list_project_files(workspace, design_id="design-write-dot-relpath")["files"]
        )
        assert after_listing == before_listing

    def test_existing_subdir_relpath_raises_workspace_path_error_and_writes_nothing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-write-subdir-relpath"
        )
        project_dir = Path(result["workspace_dir"])
        subdir = project_dir / "Experts" / "SubDir"
        subdir.mkdir()
        before_listing = set(
            list_project_files(workspace, design_id="design-write-subdir-relpath")["files"]
        )

        with pytest.raises(WorkspacePathError):
            write_project_file(
                workspace,
                design_id="design-write-subdir-relpath",
                relpath="SubDir",
                content="// entry/exit logic",
            )

        assert subdir.is_dir()
        assert list(subdir.iterdir()) == []
        after_listing = set(
            list_project_files(workspace, design_id="design-write-subdir-relpath")["files"]
        )
        assert after_listing == before_listing

    def test_colon_relpath_raises_workspace_path_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design_obj, _result = _register(
            conn, tmp_path, design_id="design-write-ads"
        )

        with pytest.raises(WorkspacePathError):
            write_project_file(
                workspace,
                design_id="design-write-ads",
                relpath="MyEA.mq5:hidden:$DATA",
                content="// entry/exit logic",
            )

    def test_write_against_absent_design_raises_design_registration_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        # A scaffolded-but-never-drafted workspace is unreachable through
        # register_strategy_design() itself (draft is the last step) --
        # exercised here directly against the workspace's own
        # write_project_file() guard by pointing at a design_id whose
        # workspace directory was scaffolded out-of-band, with no
        # strategy_designs row at all.
        workspace = _workspace(conn, tmp_path)
        from rtb.flow.generation import scaffold_project

        scaffold_project(
            _design(strategy_id="design-write-absent"),
            candidate_id="design-write-absent",
            workspace_root=workspace.workspace_root,
            kernel_root=workspace.kernel_root,
        )

        with pytest.raises(DesignRegistrationError):
            write_project_file(
                workspace,
                design_id="design-write-absent",
                relpath="MyEA.mq5",
                content="// entry/exit logic",
            )

    def test_write_reads_lifecycle_after_acquiring_shared_lock(
        self, conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        workspace, _campaign, _design_obj, _result = _register(
            conn, tmp_path, design_id="design-write-locked-lifecycle"
        )
        original_get = StrategyDesignRepository.get

        def assert_locked_get(repository: StrategyDesignRepository, design_id: str):
            assert conn.in_transaction
            return original_get(repository, design_id)

        monkeypatch.setattr(authoring_module.StrategyDesignRepository, "get", assert_locked_get)
        write_project_file(
            workspace,
            design_id="design-write-locked-lifecycle",
            relpath="locked.mq5",
            content="// entry/exit logic",
        )


class TestKernelIntegrityPreserved:
    def test_kernel_hashes_unchanged_after_full_escape_write_battery(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-kernel-integrity"
        )
        register_strategy_design(
            workspace,
            design=_design(strategy_id="design-kernel-integrity-sibling"),
            design_id="design-kernel-integrity-sibling",
            campaign_id=campaign.id,
            created_at_utc="2020-02-01T00:00:00Z",
        )
        project_dir = Path(result["workspace_dir"])
        before_hashes = _project_kernel_hashes(project_dir)
        assert before_hashes == _kernel_hashes()

        escape_attempts = [
            "../../evil.txt",
            "/etc/passwd",
            "C:/Windows/x",
            "../design-kernel-integrity-sibling/Experts/x.mq5",
            "../Include/RTB/StrategyContext.mqh",
        ]
        for relpath in escape_attempts:
            with pytest.raises(WorkspacePathError):
                write_project_file(
                    workspace,
                    design_id="design-kernel-integrity",
                    relpath=relpath,
                    content="// tampered",
                )

        experts_dir = project_dir / "Experts"
        outside_dir = tmp_path / "outside_kernel_integrity_target"
        outside_dir.mkdir()
        link_path = experts_dir / "escape_link"
        try:
            os.symlink(str(outside_dir), str(link_path), target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            pytest.skip(
                f"symlink creation requires elevated privilege on this host: {exc} -- "
                "kernel-integrity proof over the non-symlink escape battery above still ran"
            )
        with pytest.raises(WorkspacePathError):
            write_project_file(
                workspace,
                design_id="design-kernel-integrity",
                relpath="escape_link/evil.mq5",
                content="// tampered",
            )

        after_hashes = _project_kernel_hashes(project_dir)
        assert after_hashes == before_hashes == _kernel_hashes()


class TestLexicalDesignRootSymlink:
    def test_list_refuses_in_tree_design_root_symlink(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design, _ = _register(conn, tmp_path, design_id="design-link-01")
        root = Path(workspace.workspace_root)
        target = root / "real-design-link-01"
        (root / "design-link-01").rename(target)
        try:
            (root / "design-link-01").symlink_to(target, target_is_directory=True)
        except OSError as exc:
            pytest.skip(f"symlink unavailable: {exc}")
        with pytest.raises(WorkspacePathError):
            list_project_files(workspace, design_id="design-link-01")


class TestRegisterSurfacesProjectLayoutErrorForJunctionedWorkspaceRoot:
    """Round 3, cross-agent Judgment Day, parent-verification follow-up
    (design.md § D4 correction): `register_strategy_design()` delegates
    to `scaffold_project()` (step 5 of its own docstring), which now
    refuses a junctioned `workspace_root` (C3) -- a request that used to
    SUCCEED against `main` now fails closed, intentionally. This proves
    the boundary stays COHERENT: `ProjectLayoutError` propagates (the
    SAME type this exact call path already documented raising for an
    unsafe `candidate_id`/missing kernel file, before this round), never
    a raw, untyped OS exception, and never silently rewrapped as
    `WorkspacePathError`."""

    def test_junctioned_workspace_root_raises_project_layout_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        if os.name != "nt":
            pytest.skip("directory junctions are a Windows-only construct")

        real_target = tmp_path / "outside-workspace-root"
        real_target.mkdir()
        workspace_root = tmp_path / "generation"
        completed = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(workspace_root), str(real_target)],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            pytest.skip(f"junction creation unavailable: {completed.stderr or completed.stdout}")

        workspace = AuthoringWorkspace(
            conn=conn, workspace_root=workspace_root, kernel_root=DEFAULT_KERNEL_ROOT
        )
        campaign = _make_campaign(conn)
        design = _design(strategy_id="design-junctioned-root-01")

        with pytest.raises(ProjectLayoutError):
            register_strategy_design(
                workspace,
                design=design,
                design_id="design-junctioned-root-01",
                campaign_id=campaign.id,
                created_at_utc="2020-02-01T00:00:00Z",
            )

        # Nothing was ever written through the junctioned workspace_root
        # into the real, outside-the-nominal-tree target.
        assert not (real_target / "design-junctioned-root-01").exists()
        # And no row was drafted -- scaffold failing BEFORE the draft
        # insert (step 5, before step 7) leaves no orphaned identity claim.
        assert StrategyDesignRepository(conn).get("design-junctioned-root-01") is None


class TestWriteExtensionAllowlist:
    """Judgment-Day round 1, CRITICAL group: the static validator reads
    exactly ONE `.mq5` text, so any other source file authored here
    would reach the compiler having passed no check at all. Two proven
    consequences while any extension was accepted: a `.mqh` helper could
    carry a trade-mutation call the scanner never saw, and a file named
    after an audited kernel header could shadow it (MQL5 resolves a
    quoted `#include` against the including file's own directory first).
    The compiled `.ex5` is a sibling inside this same write base, so it
    was overwritable too."""

    def test_mqh_helper_is_refused_and_writes_nothing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design, _ = _register(conn, tmp_path, design_id="design-ext-01")
        before = list_project_files(workspace, design_id="design-ext-01")["files"]

        with pytest.raises(WorkspacePathError):
            write_project_file(
                workspace,
                design_id="design-ext-01",
                relpath="helper.mqh",
                content="// smuggled",
            )

        assert list_project_files(workspace, design_id="design-ext-01")["files"] == before

    def test_kernel_named_shadow_header_is_refused(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design, _ = _register(conn, tmp_path, design_id="design-ext-02")

        with pytest.raises(WorkspacePathError):
            write_project_file(
                workspace,
                design_id="design-ext-02",
                relpath="TradeManagement.mqh",
                content="// shadow",
            )

    def test_compiled_artifact_extension_is_refused(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design, _ = _register(conn, tmp_path, design_id="design-ext-03")

        with pytest.raises(WorkspacePathError):
            write_project_file(
                workspace,
                design_id="design-ext-03",
                relpath="anything.ex5",
                content="not a compiled binary",
            )

    def test_mq5_source_is_still_writable(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design, _ = _register(conn, tmp_path, design_id="design-ext-04")

        result = write_project_file(
            workspace,
            design_id="design-ext-04",
            relpath="design-ext-04.mq5",
            content="// ok",
        )

        assert result["bytes_written"] == len(b"// ok")


class TestWriteRelpathMustBeBareFilename:
    """End-to-end audit finding: `write_project_file` reported SUCCESS
    while writing a file nothing in this codebase can ever read.

    `relpath="Experts/<strategy_id>.mq5"` -- the exact string
    `list_project_files()`/`read_project_file()` hand back for the
    authored source -- returned
    `{"relpath": ..., "bytes_written": 3641}` and landed the bytes at
    `<design_root>/Experts/Experts/<strategy_id>.mq5`. Every guard
    passed honestly: `write_project_file` resolves `relpath` under
    `design_root/Experts` while list/read resolve under `design_root`,
    so the doubled prefix is genuinely CONTAINED, genuinely `.mq5`, and
    step 10's `mkdir(parents=True)` created the nested directory. The
    next pipeline step then raised `SourceArtifactMissingError ...
    write_project_file must run first`, blaming the caller for a tool
    that had just reported success."""

    def test_experts_prefixed_relpath_is_refused_and_creates_nothing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The regression test for the finding itself: the doubled
        `Experts/Experts` directory must not exist afterwards, proving
        the refusal fires before any filesystem side effect."""
        workspace, _campaign, _design, result = _register(
            conn, tmp_path, design_id="design-bare-01"
        )
        experts_dir = Path(result["workspace_dir"]) / "Experts"
        before = list_project_files(workspace, design_id="design-bare-01")["files"]

        with pytest.raises(WorkspacePathError, match="bare filename"):
            write_project_file(
                workspace,
                design_id="design-bare-01",
                relpath="Experts/design-bare-01.mq5",
                content="// entry/exit logic",
            )

        assert not (experts_dir / "Experts").exists()
        assert list_project_files(workspace, design_id="design-bare-01")["files"] == before

    def test_refusal_names_the_experts_prefix_mistake_and_the_bare_filename(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The message has to be actionable: list/read hand the caller
        exactly the offending string, so the refusal must say which base
        each side speaks and what to pass instead."""
        workspace, _campaign, _design, _ = _register(conn, tmp_path, design_id="design-bare-02")

        with pytest.raises(WorkspacePathError) as exc_info:
            write_project_file(
                workspace,
                design_id="design-bare-02",
                relpath="Experts/design-bare-02.mq5",
                content="// entry/exit logic",
            )

        message = str(exc_info.value)
        assert "Experts/design-bare-02.mq5" in message
        assert "read_project_file" in message
        assert "'design-bare-02.mq5'" in message

    def test_any_other_nested_relpath_is_refused(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Same finding, generalized: the rule is "no directory
        component", not "no `Experts/` prefix" -- a single statically-
        analysed translation unit (step 8b's own invariant) has no
        legitimate subdirectory, and every nested path produced an
        unreachable file."""
        workspace, _campaign, _design, result = _register(
            conn, tmp_path, design_id="design-bare-03"
        )
        experts_dir = Path(result["workspace_dir"]) / "Experts"

        with pytest.raises(WorkspacePathError, match="bare filename"):
            write_project_file(
                workspace,
                design_id="design-bare-03",
                relpath="sub/design-bare-03.mq5",
                content="// entry/exit logic",
            )

        assert not (experts_dir / "sub").exists()

    def test_backslash_separated_relpath_is_refused(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Windows treats `\\` as a separator too, so a `PurePosixPath`-
        only check would see one segment here while `write_base /
        relpath` still resolved into a subdirectory. Both path flavours
        are consulted, mirroring `_validate_relpath_shape()`."""
        workspace, _campaign, _design, _ = _register(conn, tmp_path, design_id="design-bare-04")

        with pytest.raises(WorkspacePathError, match="bare filename"):
            write_project_file(
                workspace,
                design_id="design-bare-04",
                relpath="Experts\\design-bare-04.mq5",
                content="// entry/exit logic",
            )

    def test_bare_filename_still_writes_into_the_experts_directory(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Over-strictness guard: the correct spelling must still land at
        `<design_root>/Experts/<name>.mq5`, and `read_project_file` must
        still see it under its own DESIGN-ROOT-relative `Experts/`
        prefix -- the asymmetry is preserved, not flattened."""
        workspace, _campaign, _design, result = _register(
            conn, tmp_path, design_id="design-bare-05"
        )
        project_dir = Path(result["workspace_dir"])

        write_result = write_project_file(
            workspace,
            design_id="design-bare-05",
            relpath="design-bare-05.mq5",
            content="// entry/exit logic",
        )

        assert write_result["relpath"] == "design-bare-05.mq5"
        assert (project_dir / "Experts" / "design-bare-05.mq5").read_text(
            encoding="utf-8"
        ) == "// entry/exit logic"
        assert not (project_dir / "Experts" / "Experts").exists()
        assert (
            "Experts/design-bare-05.mq5"
            in list_project_files(workspace, design_id="design-bare-05")["files"]
        )


class TestDesignDirectionDeclarationPersistsAndStaysWriteOnce:
    """Feature `reusable-strategy-library`, work unit T4a, at the AUTHORING boundary.

    The declaration has to be a fact about the FROZEN design, not about a later
    caller's memory of it: `register_strategy_design()` writes
    `design.model_dump_json()` into the write-once `strategy_designs.design_json`
    (migration 016), and every later reader -- the publication service, the reuse
    preview, the mint -- reads it back from there. What is pinned here is that
    the declaration really lands in that document and that nothing can rewrite it
    afterwards, because a direction that could be edited after minting would let
    a verified example be attached to an authorship that never carried it.
    """

    def test_the_declaration_is_persisted_into_the_write_once_design_document(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _workspace_used, _campaign, design, result = _register(
            conn,
            tmp_path,
            design=_design(strategy_id="design-directions-01").model_copy(
                update={"declared_directions": (Direction.LONG,)}
            ),
            design_id="design-directions-01",
        )

        record = StrategyDesignRepository(conn).get(str(result["design_id"]))
        assert record is not None
        assert json.loads(record.design_json)["declared_directions"] == ["long"]
        restored = StrategyDesign.model_validate_json(record.design_json)
        assert restored.declared_directions == (Direction.LONG,)
        assert restored == design

    def test_the_persisted_document_records_the_absence_as_null(
        self, conn: sqlite3.Connection
    ) -> None:
        """A design that declares nothing persists `"declared_directions": null`.

        `null` here means UNKNOWN, exactly like the key's absence in a document
        written before this field existed -- and that legacy shape is pinned
        below, because those rows must stay constructible forever. The
        provenance DOCUMENT, which is what a library version hashes into its
        identity, is where the key is omitted entirely for an undeclared chain
        (`NativeAuthorshipProvenance.to_document()`, pinned in
        `test_strategy_library_publication.py`).

        The row is written through `_draft_legacy_design_row()` rather than
        `register_strategy_design()` precisely because T4a now REFUSES an
        undeclared registration: what is pinned here is the bytes such a row
        already carries in every database written before T4a, not a way to
        create a new one.
        """
        campaign = _make_campaign(conn, campaign_id="camp-design-directions-02")
        _draft_legacy_design_row(
            conn, campaign_id=campaign.id, design_id="design-directions-02"
        )

        record = StrategyDesignRepository(conn).get("design-directions-02")
        assert record is not None
        assert json.loads(record.design_json)["declared_directions"] is None
        assert StrategyDesign.model_validate_json(
            record.design_json
        ).declared_directions is None

    def test_a_document_written_before_the_field_existed_still_reads_back(
        self, conn: sqlite3.Connection
    ) -> None:
        """Read-back IS construction (R2-B). A stored design with no
        `declared_directions` key at all -- every row registered before T4a --
        must construct, and must read as UNKNOWN rather than as a claim."""
        campaign = _make_campaign(conn, campaign_id="camp-design-directions-06")
        _draft_legacy_design_row(
            conn, campaign_id=campaign.id, design_id="design-directions-06"
        )
        record = StrategyDesignRepository(conn).get("design-directions-06")
        assert record is not None
        legacy = record.design_json.replace('"declared_directions":null,', "", 1)
        assert '"declared_directions"' not in legacy

        restored = StrategyDesign.model_validate_json(legacy)

        assert restored.declared_directions is None
        assert restored.strategy_id == "design-directions-06"

    def test_the_persisted_declaration_cannot_be_rewritten_by_raw_sql(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Migration 016's `strategy_designs_design_json_immutable` trigger is the
        structural half of "no caller-supplied direction override": even a writer
        with SQL access cannot turn a declared LONG design into a SHORT one."""
        _workspace_used, _campaign, design, result = _register(
            conn,
            tmp_path,
            design=_design(strategy_id="design-directions-03").model_copy(
                update={"declared_directions": (Direction.LONG,)}
            ),
            design_id="design-directions-03",
        )
        tampered = design.model_copy(update={"declared_directions": (Direction.SHORT,)})

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE strategy_designs SET design_json = ? WHERE design_id = ?",
                (tampered.model_dump_json(), str(result["design_id"])),
            )

        record = StrategyDesignRepository(conn).get(str(result["design_id"]))
        assert record is not None
        assert StrategyDesign.model_validate_json(
            record.design_json
        ).declared_directions == (Direction.LONG,)

    def test_the_declaration_does_not_change_the_structural_fingerprint(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """`rtb.flow.fingerprint` deliberately omits direction and documents the
        resulting collision as accepted for an ADVISORY mechanism. T4a does not
        change that: adding a declaration must not silently re-fingerprint
        already-registered designs, which would split one family's history in two."""
        plain = _design(strategy_id="design-directions-04", declared_directions=None)
        declared = plain.model_copy(update={"declared_directions": (Direction.LONG,)})

        assert strategy_fingerprint(plain) == strategy_fingerprint(declared)

    def test_the_prior_attempt_memory_still_reports_the_family(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """A declaration is not a new family: `check_prior_attempts` keeps
        answering by structural fingerprint, so re-declaring the same structure
        cannot reset what the factory already measured. The undeclared row is
        drafted directly (`_draft_legacy_design_row()`) because T4a refuses an
        undeclared registration; the DECLARED design is compared without being
        registered at all, so this still asserts the read-side claim and
        nothing about the new admission rule."""
        campaign = _make_campaign(conn, campaign_id="camp-design-directions-05")
        design = _design(strategy_id="design-directions-05", declared_directions=None)
        _draft_legacy_design_row(
            conn,
            campaign_id=campaign.id,
            design_id="design-directions-05",
            design=design,
        )
        declared = design.model_copy(update={"declared_directions": (Direction.LONG,)})
        workspace = _workspace(conn, tmp_path)

        first = check_prior_attempts(workspace, design=design)
        second = check_prior_attempts(workspace, design=declared)

        assert first["prior_attempts"]  # The legacy row is actually in the family.
        assert second["fingerprint"] == first["fingerprint"]
        assert second["family_memory"] == first["family_memory"]
        assert second["prior_attempts"] == first["prior_attempts"]


# --- the non-replacing exclusive create (feature `reusable-strategy-library`,
# work unit T4b) ------------------------------------------------------------


def _junction_or_skip(link: Path, target: Path) -> None:
    """A real Windows directory junction, or a skip where unavailable."""
    if os.name != "nt":
        pytest.skip("directory junctions are a Windows-only construct")
    completed = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        pytest.skip(f"junction creation unavailable: {completed.stderr or completed.stdout}")
    assert not os.path.islink(str(link))


def _experts_dir(result: dict[str, object]) -> Path:
    return Path(str(result["workspace_dir"])) / "Experts"


def _files_hashes(root: Path) -> dict[str, str]:
    """Every file under `root` by relative path, with its digest.

    A WHOLE-TREE snapshot, so a test can assert "nothing else moved" without
    enumerating what it expects to be there: a deleted, added or rewritten file
    all show up as a difference.
    """
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file()
    }


class TestWriteProjectFileExclusive:
    """`write_project_file_exclusive` -- the create that cannot replace.

    `write_project_file()` keeps its REPLACE semantics, because the ordinary
    LLM-authored path asks for them ("write my content at this name") and its
    callers' RED matrix already describes exactly that. This sibling exists for
    confined library materialization, where the destination is DERIVED from the
    design's own persisted row and a file that already exists is either exactly
    the source being materialized -- a verified no-op, which is what makes a
    retry idempotent -- or a refusal. Nothing here may delete, truncate or
    replace a file it did not create.
    """

    def test_an_absent_destination_is_created_exclusively(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-excl-01"
        )
        content = "// the only bytes this call may create\n"

        outcome = write_project_file_exclusive(
            workspace, design_id="design-excl-01", content=content
        )

        written = _experts_dir(result) / "design-excl-01.mq5"
        assert outcome.created is True
        assert outcome.relpath == "design-excl-01.mq5"
        assert outcome.bytes_written == len(content.encode("utf-8"))
        assert outcome.content_sha256 == hashlib.sha256(content.encode("utf-8")).hexdigest()
        assert written.read_bytes() == content.encode("utf-8")

    def test_the_destination_comes_from_the_strategy_id_not_the_design_id(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The native pipeline reads `Experts/<strategy_id>.mq5`.

        A destination built from the design_id would land beside it, where
        `compile_project`/`freeze_and_mint` never look, and the create would
        report success for a file nothing reads.
        """
        workspace, _campaign, _design_obj, result = _register(
            conn,
            tmp_path,
            design=_design(strategy_id="strategy-own-name-01"),
            design_id="design-excl-02",
        )

        outcome = write_project_file_exclusive(
            workspace, design_id="design-excl-02", content="// ok\n"
        )

        assert outcome.relpath == "strategy-own-name-01.mq5"
        assert (_experts_dir(result) / "strategy-own-name-01.mq5").read_bytes() == b"// ok\n"
        assert not (_experts_dir(result) / "design-excl-02.mq5").exists()

    def test_an_identical_destination_is_a_verified_no_op_that_writes_nothing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Byte equality is what decides, not which route wrote the file first.

        The destination's modification time is pinned to a fixed past instant
        BEFORE the call: any write, even one of byte-identical content, moves it
        to the present, so an unchanged stamp is evidence that the no-op really
        only compared.
        """
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-excl-03"
        )
        content = "// identical\n"
        write_project_file(
            workspace,
            design_id="design-excl-03",
            relpath="design-excl-03.mq5",
            content=content,
        )
        written = _experts_dir(result) / "design-excl-03.mq5"
        stamp = 1_000_000_000_000_000_000
        os.utime(written, ns=(stamp, stamp))

        outcome = write_project_file_exclusive(
            workspace, design_id="design-excl-03", content=content
        )

        assert outcome.created is False
        assert outcome.bytes_written == 0
        assert outcome.relpath == "design-excl-03.mq5"
        assert outcome.content_sha256 == hashlib.sha256(content.encode("utf-8")).hexdigest()
        assert written.read_bytes() == content.encode("utf-8")
        assert written.stat().st_mtime_ns == stamp

    def test_a_read_only_identical_destination_still_reports_the_no_op(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The no-op path cannot be a write: the OS would refuse one.

        A read-only file can be read and cannot be opened for writing, so a
        successful call against one is proof that this path only READ it. It is
        the second, independent form of the evidence above -- and it holds on
        every platform, unlike a timestamp comparison.
        """
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-excl-04"
        )
        content = "// read only\n"
        write_project_file(
            workspace,
            design_id="design-excl-04",
            relpath="design-excl-04.mq5",
            content=content,
        )
        written = _experts_dir(result) / "design-excl-04.mq5"
        os.chmod(written, 0o444)
        try:
            outcome = write_project_file_exclusive(
                workspace, design_id="design-excl-04", content=content
            )
        finally:
            os.chmod(written, 0o666)

        assert outcome.created is False
        assert written.read_bytes() == content.encode("utf-8")

    def test_a_differing_destination_is_refused_and_left_untouched(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The collision this rule exists for: the LLM-authored path.

        `write_project_file` writes the same `Experts/<strategy_id>.mq5` this
        helper targets, so the realistic conflict is a design whose source was
        authored by hand. It survives the refusal byte for byte.
        """
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-excl-05"
        )
        authored = "// authored by hand for a different strategy\n"
        write_project_file(
            workspace,
            design_id="design-excl-05",
            relpath="design-excl-05.mq5",
            content=authored,
        )
        written = _experts_dir(result) / "design-excl-05.mq5"
        before = _files_hashes(Path(str(result["workspace_dir"])))

        with pytest.raises(ProjectSourceConflictError) as refused:
            write_project_file_exclusive(
                workspace, design_id="design-excl-05", content="// the library's source\n"
            )

        assert "design-excl-05.mq5" in str(refused.value)
        assert written.read_bytes() == authored.encode("utf-8")
        assert _files_hashes(Path(str(result["workspace_dir"]))) == before

    def test_the_helper_accepts_no_caller_supplied_path(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """There is no `relpath` parameter, so there is nothing to get wrong.

        `write_project_file()`'s step 4b exists because callers kept passing the
        read surface's `Experts/<name>.mq5` string into a writer that resolves
        under `Experts/`. A destination DERIVED from the design's own row cannot
        express that mistake at all, and this pins the absence rather than the
        refusal.
        """
        workspace, _campaign, _design_obj, _result = _register(
            conn, tmp_path, design_id="design-excl-06"
        )
        before = list_project_files(workspace, design_id="design-excl-06")["files"]

        with pytest.raises(TypeError):
            write_project_file_exclusive(  # type: ignore[call-arg]
                workspace,
                design_id="design-excl-06",
                relpath="Experts/design-excl-06.mq5",
                content="// x",
            )

        assert list_project_files(workspace, design_id="design-excl-06")["files"] == before
        assert not any(name.endswith(".mq5") for name in before)

    def test_different_bytes_created_between_the_row_read_and_the_create_are_refused(
        self, conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """THE RACE. A writer gets there after every check and before the open.

        `StrategyDesignRepository.get()` is the read this helper performs to
        derive the destination and to prove the row is DRAFTED, and the exclusive
        create happens after it. Planting a file from inside that read is exactly
        the interval a plain `write_bytes` could not defend -- the create must
        fail, the planted bytes must be compared, and the refusal must leave them
        alone.
        """
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-excl-07"
        )
        planted = b"// planted after the checks, before the open\n"
        written = _experts_dir(result) / "design-excl-07.mq5"
        original_get = StrategyDesignRepository.get

        def plant_after_read(self: StrategyDesignRepository, design_id: str):
            record = original_get(self, design_id)
            written.write_bytes(planted)
            return record

        monkeypatch.setattr(StrategyDesignRepository, "get", plant_after_read)

        with pytest.raises(ProjectSourceConflictError):
            write_project_file_exclusive(
                workspace, design_id="design-excl-07", content="// the library's source\n"
            )

        assert written.read_bytes() == planted

    def test_identical_bytes_created_between_the_row_read_and_the_create_are_a_no_op(
        self, conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The same race with the SAME bytes is a verified no-op, not a refusal.

        A concurrent writer landing the very content this call would have created
        is a legitimate outcome, and the destination must not be rewritten to say
        so. The proof is the file's READ-ONLY attribute: the injected writer
        lands the identical bytes and then makes them unwritable, so a helper
        that tried to create or rewrite would fail instead of returning.
        """
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-excl-08"
        )
        content = "// the library's own source\n"
        written = _experts_dir(result) / "design-excl-08.mq5"
        original_get = StrategyDesignRepository.get

        def plant_after_read(self: StrategyDesignRepository, design_id: str):
            record = original_get(self, design_id)
            written.write_bytes(content.encode("utf-8"))
            os.chmod(written, 0o444)
            return record

        monkeypatch.setattr(StrategyDesignRepository, "get", plant_after_read)
        try:
            outcome = write_project_file_exclusive(
                workspace, design_id="design-excl-08", content=content
            )
        finally:
            os.chmod(written, 0o666)

        assert outcome.created is False
        assert outcome.bytes_written == 0
        assert outcome.relpath == "design-excl-08.mq5"
        assert written.read_bytes() == content.encode("utf-8")

    def test_a_junctioned_experts_directory_refuses_and_creates_nothing_outside(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The namespace guard: `Experts/` redirected away from the design.

        A junction needs no elevated privilege on Windows and is invisible to
        `os.path.islink`, so the create must be stopped by the same shared
        ancestor guard the ordinary writer uses -- and nothing may land in the
        redirected directory.
        """
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-excl-09"
        )
        experts = _experts_dir(result)
        outside = tmp_path / "exclusive-outside"
        outside.mkdir()
        experts.rmdir()
        _junction_or_skip(experts, outside)

        with pytest.raises(WorkspacePathError) as refused:
            write_project_file_exclusive(
                workspace, design_id="design-excl-09", content="// escaped\n"
            )

        assert "symlink" in str(refused.value)
        assert list(outside.iterdir()) == []

    def test_a_symlinked_destination_is_refused_and_its_target_untouched(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The exclusive create is not the only guard: the leaf is refused too.

        `O_CREAT|O_EXCL` would already refuse a symlink (POSIX fails it by
        construction, Windows' `CREATE_NEW` sees something present), but the
        refusal must come from this module's own sandbox and must name the
        symlink -- so the case is pinned rather than left to the OS.
        """
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-excl-10"
        )
        target = tmp_path / "symlinked-destination.txt"
        target.write_bytes(b"// untouched\n")
        written = _experts_dir(result) / "design-excl-10.mq5"
        try:
            written.symlink_to(target)
        except (OSError, NotImplementedError) as exc:
            pytest.skip(f"symlink creation unavailable on this host: {exc}")

        with pytest.raises(WorkspacePathError) as refused:
            write_project_file_exclusive(
                workspace, design_id="design-excl-10", content="// through the link\n"
            )

        assert "symlink" in str(refused.value)
        assert target.read_bytes() == b"// untouched\n"

    def test_a_generated_design_is_refused_and_nothing_is_created(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Lifecycle coupling: a finalized design can never receive source.

        The same DRAFTED-only rule `write_project_file()` enforces, re-read
        inside the shared write lock -- so a concurrent finalizer cannot be raced
        either.
        """
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-excl-11"
        )
        StrategyDesignRepository(conn).finalize_failed(
            design_id="design-excl-11",
            failure_stage="compile",
            finalized_at_utc="2020-02-02T00:00:00Z",
        )

        with pytest.raises(DesignRegistrationError):
            write_project_file_exclusive(
                workspace, design_id="design-excl-11", content="// too late\n"
            )

        assert not (_experts_dir(result) / "design-excl-11.mq5").exists()

    def test_the_kernel_and_unrelated_artifacts_survive_the_exclusive_create(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Creating one file touches nothing else in the workspace.

        The compiled binary, a peer design's source and the scaffolded metadata
        are all files this call did not create, so the operation may neither
        delete nor rewrite them -- and the audited kernel copy stays hash-pinned.
        """
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-excl-12"
        )
        design_root = Path(str(result["workspace_dir"]))
        experts = _experts_dir(result)
        compiled = experts / "design-excl-12.ex5"
        compiled.write_bytes(b"\x00not-a-real-binary")
        peer = experts / "another-design.mq5"
        peer.write_bytes(b"// another design's source\n")
        before_kernel = _project_kernel_hashes(design_root)
        before_files = _files_hashes(design_root)

        write_project_file_exclusive(
            workspace, design_id="design-excl-12", content="// the new source\n"
        )

        after_files = _files_hashes(design_root)
        assert compiled.read_bytes() == b"\x00not-a-real-binary"
        assert peer.read_bytes() == b"// another design's source\n"
        assert all(after_files[name] == digest for name, digest in before_files.items())
        assert set(after_files) - set(before_files) == {"Experts/design-excl-12.mq5"}
        assert _project_kernel_hashes(design_root) == before_kernel == _kernel_hashes()

    def test_the_ordinary_writer_keeps_replacing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """`write_project_file` is UNCHANGED: it still replaces its target.

        The narrowing must not leak into the LLM-authored path, whose callers ask
        for exactly those semantics (an authoring session fixes its own source by
        writing it again). Two functions, two contracts, pinned side by side.
        """
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-excl-13"
        )
        written = _experts_dir(result) / "design-excl-13.mq5"
        write_project_file(
            workspace,
            design_id="design-excl-13",
            relpath="design-excl-13.mq5",
            content="// first draft\n",
        )

        write_project_file(
            workspace,
            design_id="design-excl-13",
            relpath="design-excl-13.mq5",
            content="// corrected draft\n",
        )

        assert written.read_bytes() == b"// corrected draft\n"


class TestDeclaredDirectionsRequiredAtRegistration:
    """Feature `rtbmt5-001-pivot-r2-verification`, work unit T4a, at the
    AUTHORING boundary `register_strategy_design()` composes
    (validate -> get-precheck -> scaffold -> draft).

    A missing declaration must be refused by the FIRST step, so no
    workspace directory is scaffolded and no `strategy_designs` row is
    drafted: the refusal leaves no partial durable work to clean up, and
    the corrected retry is an ordinary first registration rather than a
    recovery.
    """

    def test_a_missing_declaration_is_refused_before_scaffolding(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn)
        workspace = _workspace(conn, tmp_path)

        with pytest.raises(DirectionDeclarationError, match="declared_directions"):
            register_strategy_design(
                workspace,
                design=_design(
                    strategy_id="design-direction-01", declared_directions=None
                ),
                design_id="design-direction-01",
                campaign_id=campaign.id,
                created_at_utc="2020-02-01T00:00:00Z",
            )

        assert StrategyDesignRepository(conn).get("design-direction-01") is None
        assert not (tmp_path / "generation" / "design-direction-01").exists()

    @pytest.mark.parametrize(
        ("label", "declared_directions"),
        [
            ("long", (Direction.LONG,)),
            ("short", (Direction.SHORT,)),
            ("both", (Direction.LONG, Direction.SHORT)),
        ],
    )
    def test_a_declared_direction_set_registers_and_persists_exactly(
        self,
        conn: sqlite3.Connection,
        tmp_path: Path,
        label: str,
        declared_directions: tuple[Direction, ...],
    ) -> None:
        campaign = _make_campaign(conn, campaign_id=f"camp-direction-{label}")
        design_id = f"design-direction-{label}"
        design = _design(strategy_id=design_id, declared_directions=declared_directions)

        result = register_strategy_design(
            _workspace(conn, tmp_path),
            design=design,
            design_id=design_id,
            campaign_id=campaign.id,
            created_at_utc="2020-02-01T00:00:00Z",
        )

        assert result["status"] == "DRAFTED"
        record = StrategyDesignRepository(conn).get(design_id)
        assert record is not None
        assert StrategyDesign.model_validate_json(record.design_json).declared_directions == (
            declared_directions
        )

    def test_a_corrected_retry_registers_once_and_a_duplicate_retry_preserves_authored_content(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The refusal is retryable and idempotent: the corrected
        declaration registers on the next attempt, and the later duplicate
        attempt is refused by the pre-scaffold get-precheck, which is what
        preserves content written after the successful registration."""
        campaign = _make_campaign(conn, campaign_id="camp-direction-retry")
        design_id = "design-direction-retry-01"
        workspace = _workspace(conn, tmp_path)

        with pytest.raises(DirectionDeclarationError):
            register_strategy_design(
                workspace,
                design=_design(strategy_id=design_id, declared_directions=None),
                design_id=design_id,
                campaign_id=campaign.id,
                created_at_utc="2020-02-01T00:00:00Z",
            )

        declared = _design(strategy_id=design_id, declared_directions=(Direction.LONG,))
        result = register_strategy_design(
            workspace,
            design=declared,
            design_id=design_id,
            campaign_id=campaign.id,
            created_at_utc="2020-02-01T00:00:01Z",
        )
        assert result["status"] == "DRAFTED"

        write_project_file(
            workspace,
            design_id=design_id,
            relpath="d1.mq5",
            content="// authored content, must survive a duplicate retry",
        )
        authored_file = Path(result["workspace_dir"]) / "Experts" / "d1.mq5"
        assert authored_file.is_file()

        with pytest.raises(DesignRegistrationError):
            register_strategy_design(
                workspace,
                design=declared,
                design_id=design_id,
                campaign_id=campaign.id,
                created_at_utc="2020-02-01T00:00:02Z",
            )

        row_count = conn.execute(
            "SELECT COUNT(*) FROM strategy_designs WHERE design_id = ?", (design_id,)
        ).fetchone()[0]
        assert row_count == 1
        assert authored_file.read_text(encoding="utf-8") == (
            "// authored content, must survive a duplicate retry"
        )
