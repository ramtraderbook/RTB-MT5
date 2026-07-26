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
import os
import sqlite3
import subprocess
from pathlib import Path

import pytest

import rtb.flow.authoring as authoring_module
from rtb.flow.authoring import (
    AuthoringWorkspace,
    check_prior_attempts,
    list_project_files,
    read_project_file,
    register_strategy_design,
    write_project_file,
)
from rtb.flow.errors import (
    CapabilityPolicyError,
    DesignRegistrationError,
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


def _design(*, strategy_id: str = "authoring-design-01", sensitive: bool = False) -> StrategyDesign:
    capabilities = (
        (CapabilityDefinition(name="WebRequest", tier=CapabilityTier.SENSITIVE, rationale="x"),)
        if sensitive
        else ()
    )
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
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
        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-write-symlink"
        )
        project_dir = Path(result["workspace_dir"])
        experts_dir = project_dir / "Experts"
        outside_dir = tmp_path / "outside_symlink_target"
        outside_dir.mkdir()
        link_path = experts_dir / "escape_link"

        try:
            os.symlink(str(outside_dir), str(link_path), target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            pytest.skip(f"symlink creation requires elevated privilege on this host: {exc}")

        with pytest.raises(WorkspacePathError):
            write_project_file(
                workspace,
                design_id="design-write-symlink",
                relpath="escape_link/evil.mq5",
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
        correct check)."""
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

        with pytest.raises(WorkspacePathError, match="symlink ancestor"):
            write_project_file(
                workspace,
                design_id="design-write-dangling-ancestor",
                relpath="linked_subdir/evil.mq5",
                content="// must not be written",
            )

        assert not dangling_target.exists()

    def test_junction_ancestor_raises_before_any_write(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """R2-D (WARNING, design-round2.md § R2-D): a Windows junction
        redirects a directory exactly like a symlink but is blind to
        `Path.is_symlink()`/`os.path.islink()` -- `os.path.isjunction()`
        is the correct API. Deliberately NOT skipped on Windows (the
        project's actual deployment platform, where this matters, and
        where `mklink /J` needs no elevated privilege); only skipped
        where the platform genuinely has no junction concept at all."""
        if os.name != "nt":
            pytest.skip("directory junctions are a Windows-only construct")

        workspace, _campaign, _design_obj, result = _register(
            conn, tmp_path, design_id="design-write-junction"
        )
        project_dir = Path(result["workspace_dir"])
        experts_dir = project_dir / "Experts"
        outside_dir = tmp_path / "outside_junction_target"
        outside_dir.mkdir()
        junction_path = experts_dir / "junction_link"

        completed = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junction_path), str(outside_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            pytest.skip(f"junction creation unavailable: {completed.stderr or completed.stdout}")

        with pytest.raises(WorkspacePathError):
            write_project_file(
                workspace,
                design_id="design-write-junction",
                relpath="junction_link/evil.mq5",
                content="// must not be written",
            )

        assert not (outside_dir / "evil.mq5").exists()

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
