# ruff: noqa: E501
"""Tests for the production `python -m rtb.orchestrator` entrypoint
(change `system-a-driver-cli`, PR2, `backend/src/rtb/orchestrator/
__main__.py`) -- covers spec `orchestrator-cli-entrypoint`'s Refusal
Ordering, Entry-State Validation, Magic-Number Allocation, Pipeline
Config verify-compare, Machine-Legible Outcome Contract, Exit-Code
Taxonomy, INCONCLUSIVE Retry Hint, and Safety requirements.

Fakes only -- no real terminal, no live MT5, no real MetaEditor/backtest
process. `run_candidate_pipeline()` itself is monkeypatched (the imported
NAME inside `rtb.orchestrator.__main__`, mirroring `test_mcp_launcher.py`'s
own `mcp_main.make_real_compile_fn` monkeypatch precedent) for every test
that needs to observe how a REAL `PipelineOutcome`/exception maps to this
launcher's stdout JSON + exit code -- `run_candidate_pipeline()`'s OWN
internal correctness (gate sequencing, retry classification, entry-state
dispatch) is proven by `test_orchestrator_driver.py`/
`test_orchestrator_driver_front.py`, not here. This file's own scope is
everything BEFORE and AROUND that one call: argument parsing, the seven
read-only preflight steps, magic-number allocation, and outcome->JSON/
exit-code translation."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest

import rtb.orchestrator.__main__ as orchestrator_main
from rtb.campaign import machine
from rtb.campaign.errors import CandidateOwnershipError, IncompleteApprovalEvidenceError
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.pipeline import generate_candidate
from rtb.campaign.states import CandidateState
from rtb.fidelity import ExecutionFidelityPolicy, pipeline_profile_sha256
from rtb.mission import MissionState
from rtb.oos_metrics import OOSPromotionPolicy
from rtb.orchestrator import driver
from rtb.orchestrator.models import OutcomeKind, PipelineOutcome
from rtb.permissions.capabilities import MODE_CAPABILITIES, Capability
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode, TerminalConfig
from rtb.storage import db
from rtb.storage.campaigns import Campaign, CampaignRepository, Candidate, CandidateRepository
from rtb.storage.missions import MissionRepository
from rtb.storage.repositories import StrategyRepository
from rtb.storage.strategy_designs import StrategyDesignRepository

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

_SAFE_USAGE = CampaignUsage(
    candidate_count=1,
    generation=1,
    optimization_passes=1,
    elapsed_runtime_seconds=1.0,
    parameter_count=1,
    complexity_score=1.0,
)

_RESEARCH_TREE = "C:/MT5/Research-01"
_DECLARED_TICK_SOURCE = Path(__file__).parent / "fixtures" / "tick_terminal"

_VALID_CONFIG: dict[str, object] = {
    "walk_forward": {},
    # Both steps are INT (`1`), not `1.0`, and that is load-bearing rather
    # than cosmetic. Every candidate in this file carries
    # `params_json='{"period": 14}'` -- an int base value -- and BOTH grid
    # builders (`rtb.optimization.grid`, `rtb.sensitivity.grid`) refuse an
    # int base paired with a float step. This fixture DID declare `1.0`
    # until change `campaign-robustness-config-preflight`, which is
    # exactly how easy the trap is to fall into: the launcher tests never
    # reached either grid, so a config that would have wedged a real
    # campaign on its first drive read as the file's "valid" example.
    # Do not "tidy" these back to `1.0`.
    "sensitivity": {"perturbations": [{"name": "period", "step": 1}]},
    "monte_carlo": {},
    "optimization": {"axes": [{"name": "period", "step": 1}], "promotion_shortlist_k": 2},
    "smoke": {"window_days": 5},
}


# ---------------------------------------------------------------------------
# Fixture helpers -- duplicated locally per this codebase's own established
# convention of not importing test-only helpers across test files (see
# `test_orchestrator_driver_front.py`'s own module docstring).
# ---------------------------------------------------------------------------


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_001") -> Campaign:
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
        execution_fidelity=ExecutionFidelityPolicy(),
    )


def _make_candidate_at_generated(
    conn: sqlite3.Connection, *, campaign: Campaign, candidate_id: str = "cand_001"
) -> Candidate:
    candidate = generate_candidate(
        conn,
        campaign=campaign,
        usage=_SAFE_USAGE,
        candidate_id=candidate_id,
        params_json='{"period": 14}',
        generation=1,
        parameter_count=1,
        complexity_score=1.0,
        created_at_utc="2020-01-02T00:00:00Z",
    )
    return machine.transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.GENERATED,
        now_utc="2020-01-03T00:00:00Z",
        usage=_SAFE_USAGE,
    )


def _register_design(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    design_id: str = "design_001",
    strategy_id: str = "strat_001",
    code_sha256: str = "c" * 64,
):
    repo = StrategyDesignRepository(conn)
    repo.draft(
        campaign_id=campaign.id,
        design_id=design_id,
        design_json=json.dumps({"strategy_id": strategy_id}),
        created_at_utc="2020-01-02T00:00:00Z",
    )
    return repo.finalize_generated(
        design_id=design_id,
        candidate_id=candidate.id,
        code_sha256=code_sha256,
        finalized_at_utc="2020-01-03T00:00:00Z",
    )


def _write_config_file(tmp_path: Path, **overrides: object) -> Path:
    import copy

    data = copy.deepcopy(_VALID_CONFIG)
    data.update(overrides)
    path = tmp_path / "config" / "pipeline.json"
    path.parent.mkdir()
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _write_mq5(workspace_root: Path, *, design_id: str, strategy_id: str) -> None:
    experts_dir = workspace_root / design_id / "Experts"
    experts_dir.mkdir(parents=True, exist_ok=True)
    (experts_dir / f"{strategy_id}.mq5").write_text("// fake source", encoding="utf-8")


def _terminal_config(
    mode: Mode, terminal_id: str, *, path: str = f"{_RESEARCH_TREE}/terminal64.exe"
) -> TerminalConfig:
    return TerminalConfig(id=terminal_id, path=path, mode=mode, installed=False)


def _registry(*configs: TerminalConfig) -> TerminalRegistry:
    return TerminalRegistry(list(configs))


def _patch_registry(monkeypatch: pytest.MonkeyPatch, registry: TerminalRegistry) -> None:
    monkeypatch.setattr(orchestrator_main, "_load_registry", lambda path: registry)


@contextmanager
def _fake_stage_candidate_artifacts(*, approved, artifacts):
    """No-op stand-in for `bootstrap.stage_candidate_artifacts()` (change
    `orchestrator-candidate-staging`): yields `artifacts` UNCHANGED, with
    no filesystem I/O. Every test using this fake already fakes
    `run_candidate_pipeline` too, so it does not care about real
    terminal-tree staging -- and it MUST NOT touch `_RESEARCH_TREE`
    (`C:/MT5/Research-01`) for real, since that is often a genuine MT5
    installation on a dev box, not a disposable test fixture.
    `_approve()`'s own `research_prefix` guard is real and never
    CLI-overridable, so every test here keeps using `_RESEARCH_TREE` as
    the terminal path -- faking staging, not the terminal, is what keeps
    this a pure unit test."""
    yield artifacts


@contextmanager
def _fake_stage_candidate_artifacts_teardown_failure(*, approved, artifacts):
    """Stand-in for `bootstrap.stage_candidate_artifacts()` that behaves
    like `_fake_stage_candidate_artifacts()` up to and including the
    yield, but raises on teardown -- simulating a transiently locked
    staged file (e.g. antivirus scanning a freshly written `.ex5` on
    Windows). Used to prove a teardown failure occurring AFTER
    `run_candidate_pipeline()` already returned a durable outcome does
    not reclassify that outcome as `FAILED` (bounded fix, change
    `orchestrator-candidate-staging`)."""
    yield artifacts
    raise OSError("simulated: staged file locked during teardown")


def _argv(
    *,
    candidate_id: str,
    db_path: Path,
    config_path: Path,
    terminal_id: str = "research_01",
    symbol: str = "EURUSD",
    period: str = "M15",
    workspace_root: Path | None = None,
    tick_pin_terminal_dir: Path | None = _DECLARED_TICK_SOURCE,
    extra: list[str] | None = None,
) -> list[str]:
    argv = [
        "--candidate-id", candidate_id,
        "--db", str(db_path),
        "--registry", "unused.yaml",
        "--terminal-id", terminal_id,
        "--config", str(config_path),
        "--profile-sha256", (
            pipeline_profile_sha256(config_path) if config_path.is_file() else "a" * 64
        ),
        "--symbol", symbol,
        "--period", period,
    ]
    if workspace_root is not None:
        argv += ["--workspace-root", str(workspace_root)]
    if tick_pin_terminal_dir is not None:
        argv += ["--tick-pin-terminal-dir", str(tick_pin_terminal_dir)]
    argv += ["--oos-spend-confirmed", "true"]
    if extra:
        argv += extra
    return argv


def test_tick_source_argument_is_required_before_launcher_dispatch(
    rtb_db_path: Path, tmp_path: Path
) -> None:
    """The CLI must not manufacture or infer a tick source when omitted."""
    argv = _argv(
        candidate_id="cand_missing_tick_source",
        db_path=rtb_db_path,
        config_path=_write_config_file(tmp_path),
        tick_pin_terminal_dir=None,
    )

    with pytest.raises(SystemExit) as excinfo:
        orchestrator_main._parse_args(argv)

    assert excinfo.value.code == 2


@pytest.fixture
def rtb_db_path(tmp_path: Path) -> Path:
    path = tmp_path / "rtb.db"
    conn = db.connect(path)
    conn.close()
    return path


def _seeded_generated_candidate(
    db_path: Path, tmp_path: Path, *, candidate_id: str = "cand_001"
) -> tuple[Campaign, Candidate, str]:
    """Seeds a campaign + a `GENERATED`-state candidate + its bound,
    finalized `strategy_designs` row, plus a real `.mq5` file on disk at
    the layout `compose_candidate_artifacts()` expects. Returns
    `(campaign, candidate, workspace_root)` -- `workspace_root` as a
    `str` so callers can pass it straight into `_argv()`."""
    conn = db.connect(db_path)
    campaign = _make_campaign(conn)
    candidate = _make_candidate_at_generated(conn, campaign=campaign, candidate_id=candidate_id)
    design = _register_design(conn, campaign=campaign, candidate=candidate)
    conn.close()
    workspace_root = tmp_path / "generation"
    _write_mq5(workspace_root, design_id=design.design_id, strategy_id="strat_001")
    return campaign, candidate, workspace_root


# ---------------------------------------------------------------------------
# `_preflight_db_path` (task 5.2)
# ---------------------------------------------------------------------------


class TestPreflightDbPath:
    def test_missing_db_path_refuses_and_creates_nothing(self, tmp_path: Path) -> None:
        db_path = tmp_path / "does-not-exist.db"

        with pytest.raises(orchestrator_main._Refusal, match="does not exist"):
            orchestrator_main._preflight_db_path(db_path)

        assert not db_path.exists()

    def test_directory_at_db_path_refuses(self, tmp_path: Path) -> None:
        db_dir = tmp_path / "a-directory"
        db_dir.mkdir()

        with pytest.raises(orchestrator_main._Refusal, match="is a directory"):
            orchestrator_main._preflight_db_path(db_dir)

    def test_zero_byte_db_path_refuses(self, tmp_path: Path) -> None:
        db_path = tmp_path / "empty.db"
        db_path.touch()

        with pytest.raises(orchestrator_main._Refusal, match="0-byte"):
            orchestrator_main._preflight_db_path(db_path)

    def test_foreign_database_with_tables_at_version_zero_refuses(self, tmp_path: Path) -> None:
        db_path = tmp_path / "foreign.db"
        conn = sqlite3.connect(str(db_path))
        conn.execute("CREATE TABLE invoices (id INTEGER PRIMARY KEY)")
        conn.commit()
        conn.close()
        size_before = db_path.stat().st_size

        with pytest.raises(orchestrator_main._Refusal, match="invoices"):
            orchestrator_main._preflight_db_path(db_path)

        assert db_path.stat().st_size == size_before

    def test_a_real_rtb_database_passes_preflight(self, rtb_db_path: Path) -> None:
        orchestrator_main._preflight_db_path(rtb_db_path)  # must not raise


# ---------------------------------------------------------------------------
# `_approve` (task 5.4/5.5): unknown terminal id / non-research mode
# ---------------------------------------------------------------------------


class TestApprove:
    def test_unknown_terminal_id_refuses(self) -> None:
        registry = _registry(_terminal_config(Mode.RESEARCH, "research_01"))

        with pytest.raises(orchestrator_main._Refusal, match="does_not_exist"):
            orchestrator_main._approve(registry, "does_not_exist")

    def test_audit_readonly_terminal_refuses(self) -> None:
        registry = _registry(_terminal_config(Mode.AUDIT_READONLY, "darwinex_demo"))

        with pytest.raises(orchestrator_main._Refusal, match="darwinex_demo"):
            orchestrator_main._approve(registry, "darwinex_demo")

    def test_research_terminal_in_prefix_approves(self) -> None:
        registry = _registry(_terminal_config(Mode.RESEARCH, "research_01"))

        approved = orchestrator_main._approve(registry, "research_01")

        assert approved.terminal_id == "research_01"


# ---------------------------------------------------------------------------
# `_check_entry_state` (task 7.4/7.5): imports the driver's OWN constant
# ---------------------------------------------------------------------------


class TestCheckEntryState:
    def test_generated_is_a_valid_entry_state(self, rtb_db_path: Path) -> None:
        conn = db.connect(rtb_db_path)
        campaign = _make_campaign(conn)
        candidate = _make_candidate_at_generated(conn, campaign=campaign)

        orchestrator_main._check_entry_state(candidate)  # must not raise

    def test_candidate_rejected_is_refused(self, rtb_db_path: Path) -> None:
        conn = db.connect(rtb_db_path)
        campaign = _make_campaign(conn)
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_rejected",
            state="IDEA",
            params_json="{}",
            generation=1,
            parameter_count=1,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
        )
        rejected = machine.transition(
            conn,
            campaign=campaign,
            candidate=candidate,
            target_state=CandidateState.CANDIDATE_REJECTED,
            now_utc="2020-01-02T00:00:00Z",
            usage=_SAFE_USAGE,
        )

        with pytest.raises(orchestrator_main._Refusal, match="CANDIDATE_REJECTED"):
            orchestrator_main._check_entry_state(rejected)

    def test_idea_is_refused(self, rtb_db_path: Path) -> None:
        conn = db.connect(rtb_db_path)
        campaign = _make_campaign(conn)
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_idea",
            state="IDEA",
            params_json="{}",
            generation=1,
            parameter_count=1,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
        )

        with pytest.raises(orchestrator_main._Refusal, match="IDEA"):
            orchestrator_main._check_entry_state(candidate)

    def test_pre_check_reads_the_drivers_own_live_constant_not_a_copy(
        self, rtb_db_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Spec scenario 'The pre-check is driven by the driver's own
        constant, not a copy' (task 7.5(b)): monkeypatching
        `driver._ENTRY_STATES` to additionally admit `IDEA` must make
        THIS launcher's pre-check admit `IDEA` too -- proving the check
        reads the driver's live attribute rather than a name bound once
        at this module's own import time."""
        conn = db.connect(rtb_db_path)
        campaign = _make_campaign(conn)
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_idea_admitted",
            state="IDEA",
            params_json="{}",
            generation=1,
            parameter_count=1,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
        )
        # Sanity: without the monkeypatch, IDEA is refused (proven above).
        widened = driver._ENTRY_STATES | {CandidateState.IDEA}
        monkeypatch.setattr(driver, "_ENTRY_STATES", widened)

        orchestrator_main._check_entry_state(candidate)  # must not raise now


# ---------------------------------------------------------------------------
# `_resolve_design` (task 6.3/6.4): status/code_sha256 requirements
# ---------------------------------------------------------------------------


class TestResolveDesign:
    def test_no_bound_design_refuses(self, rtb_db_path: Path) -> None:
        conn = db.connect(rtb_db_path)
        campaign = _make_campaign(conn)
        candidate = _make_candidate_at_generated(conn, campaign=campaign)

        with pytest.raises(orchestrator_main._Refusal, match="no bound strategy_designs"):
            orchestrator_main._resolve_design(conn, candidate)

    def test_drafted_not_yet_generated_design_refuses(self, rtb_db_path: Path) -> None:
        conn = db.connect(rtb_db_path)
        campaign = _make_campaign(conn)
        candidate = _make_candidate_at_generated(conn, campaign=campaign)
        # A DRAFTED row exists but is never finalized -- get_by_candidate()
        # only finds rows already bound (finalize_generated() is what sets
        # candidate_id), so simulate "not drivable" via a design bound to a
        # DIFFERENT candidate left DRAFTED is not reachable through
        # get_by_candidate() at all; the realistic undrivable shape this
        # launcher must refuse is an empty code_sha256, covered below.
        StrategyDesignRepository(conn).draft(
            campaign_id=campaign.id,
            design_id="design_drafted",
            design_json=json.dumps({"strategy_id": "s_drafted"}),
            created_at_utc="2020-01-02T00:00:00Z",
        )

        with pytest.raises(orchestrator_main._Refusal, match="no bound strategy_designs"):
            orchestrator_main._resolve_design(conn, candidate)


# ---------------------------------------------------------------------------
# `_verify_campaign_config` (task 7.1/7.2)
# ---------------------------------------------------------------------------


class TestVerifyCampaignConfig:
    def test_first_drive_with_no_persisted_row_passes(self, rtb_db_path: Path) -> None:
        from rtb.orchestrator.bootstrap import load_pipeline_configs

        conn = db.connect(rtb_db_path)
        campaign = _make_campaign(conn)
        configs = load_pipeline_configs(_VALID_CONFIG)

        orchestrator_main._verify_campaign_config(conn, campaign, configs)  # must not raise

    def test_matching_config_on_resume_is_a_silent_no_op(self, rtb_db_path: Path) -> None:
        from rtb.orchestrator.bootstrap import load_pipeline_configs
        from rtb.storage.campaigns import CampaignRobustnessConfigRepository

        conn = db.connect(rtb_db_path)
        campaign = _make_campaign(conn)
        configs = load_pipeline_configs(_VALID_CONFIG)
        from rtb.campaign.robustness_config_store import (
            canonical_config_json,
            canonical_monte_carlo_json,
        )

        CampaignRobustnessConfigRepository(conn).put_once(
            campaign.id,
            walk_forward_json=canonical_config_json(configs.walk_forward),
            sensitivity_json=canonical_config_json(configs.sensitivity),
            monte_carlo_json=canonical_monte_carlo_json(configs.monte_carlo),
            optimization_json=canonical_config_json(configs.optimization),
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

        orchestrator_main._verify_campaign_config(conn, campaign, configs)  # must not raise

    def test_api_string_pin_matches_profile_json_integer_policy_radius(
        self, rtb_db_path: Path
    ) -> None:
        from rtb.orchestrator.bootstrap import load_pipeline_configs
        from rtb.storage.campaigns import CampaignRobustnessConfigRepository

        conn = db.connect(rtb_db_path)
        campaign = _make_campaign(conn)
        api_configs = load_pipeline_configs(_VALID_CONFIG)
        pipeline_configs = load_pipeline_configs(
            {
                **_VALID_CONFIG,
                "optimization": {
                    **_VALID_CONFIG["optimization"],
                    "promotion_plateau_radius": 1,
                },
            }
        )
        from rtb.campaign.robustness_config_store import (
            canonical_config_json,
            canonical_monte_carlo_json,
        )

        CampaignRobustnessConfigRepository(conn).put_once(
            campaign.id,
            walk_forward_json=canonical_config_json(api_configs.walk_forward),
            sensitivity_json=canonical_config_json(api_configs.sensitivity),
            monte_carlo_json=canonical_monte_carlo_json(api_configs.monte_carlo),
            optimization_json=canonical_config_json(api_configs.optimization),
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

        orchestrator_main._verify_campaign_config(conn, campaign, pipeline_configs)

    def test_contradicting_config_refuses_before_any_write(self, rtb_db_path: Path) -> None:
        from rtb.campaign.robustness_config_store import (
            canonical_config_json,
            canonical_monte_carlo_json,
        )
        from rtb.orchestrator.bootstrap import load_pipeline_configs
        from rtb.storage.campaigns import CampaignRobustnessConfigRepository

        conn = db.connect(rtb_db_path)
        campaign = _make_campaign(conn)
        first_configs = load_pipeline_configs(_VALID_CONFIG)
        CampaignRobustnessConfigRepository(conn).put_once(
            campaign.id,
            walk_forward_json=canonical_config_json(first_configs.walk_forward),
            sensitivity_json=canonical_config_json(first_configs.sensitivity),
            monte_carlo_json=canonical_monte_carlo_json(first_configs.monte_carlo),
            optimization_json=canonical_config_json(first_configs.optimization),
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        # `smoke` is deliberately NOT part of the canonical binding (design
        # D5: never persisted) -- mutate `monte_carlo`, one of the four
        # fields that IS compared.
        contradicting = load_pipeline_configs(
            {**_VALID_CONFIG, "monte_carlo": {"per_trade_cost": 999.0}}
        )

        with pytest.raises(orchestrator_main._Refusal, match="disagrees"):
            orchestrator_main._verify_campaign_config(conn, campaign, contradicting)

        # Read-only: the persisted row is untouched.
        still = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        assert still.walk_forward_json == canonical_config_json(first_configs.walk_forward)


# ---------------------------------------------------------------------------
# `_verify_robustness_config` (change `campaign-robustness-config-preflight`)
# ---------------------------------------------------------------------------


class TestVerifyRobustnessConfig:
    """A config that cannot build a grid this candidate still has to
    traverse must be refused HERE, in the launcher's preflight, and not
    merely inside the driver: `run_candidate_pipeline()` pins the config
    to the campaign write-once before the dispatch loop, so the refusal
    has to land before that pin AND before `_resolve_identity()`'s magic
    number allocation for the `REFUSED` bucket's "no side effect" promise
    to be true."""

    def test_valid_config_is_a_silent_no_op(self, rtb_db_path: Path) -> None:
        from rtb.orchestrator.bootstrap import load_pipeline_configs

        conn = db.connect(rtb_db_path)
        campaign = _make_campaign(conn)
        candidate = _make_candidate_at_generated(conn, campaign=campaign)

        orchestrator_main._verify_robustness_config(
            conn, candidate, load_pipeline_configs(_VALID_CONFIG)
        )  # must not raise

    @pytest.mark.parametrize(
        ("section", "override"),
        [
            (
                "optimization",
                {
                    "optimization": {
                        "axes": [{"name": "period", "step": 1.0}],
                        "promotion_shortlist_k": 2,
                    }
                },
            ),
            (
                "sensitivity",
                {"sensitivity": {"perturbations": [{"name": "period", "step": 1.0}]}},
            ),
        ],
    )
    def test_float_step_against_an_int_param_refuses(
        self, rtb_db_path: Path, section: str, override: dict[str, object]
    ) -> None:
        """Both grid-building sections, because `rtb.sensitivity.grid`
        carries the same int-base/float-step refusal as
        `rtb.optimization.grid` -- guarding only the latter would close
        one spelling of the defect and leave its twin open."""
        from rtb.orchestrator.bootstrap import load_pipeline_configs

        conn = db.connect(rtb_db_path)
        campaign = _make_campaign(conn)
        candidate = _make_candidate_at_generated(conn, campaign=campaign)
        configs = load_pipeline_configs({**_VALID_CONFIG, **override})

        with pytest.raises(orchestrator_main._Refusal, match=f"{section!r}"):
            orchestrator_main._verify_robustness_config(conn, candidate, configs)

    def test_refuses_before_magic_number_allocation(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The ordering half, asserted the way
        `test_missing_artifact_refuses_before_the_identity_write` asserts
        its own: the exit code alone would not catch a regression, since
        an unusable config produced a non-zero exit before this change
        too. What makes the ordering load-bearing is that NO magic number
        was allocated and NO canonical robustness config was pinned -- the
        campaign is still usable, which is the entire point."""
        from rtb.storage.campaigns import CampaignRobustnessConfigRepository

        campaign, candidate, workspace_root = _seeded_generated_candidate(
            rtb_db_path, tmp_path, candidate_id="cand_unusable_config"
        )
        _patch_registry(monkeypatch, _registry(_terminal_config(Mode.RESEARCH, "research_01")))

        def _must_not_be_called(*args, **kwargs):
            raise AssertionError("must not be called when the config preflight refuses")

        monkeypatch.setattr(orchestrator_main, "run_candidate_pipeline", _must_not_be_called)

        config_path = _write_config_file(
            tmp_path, optimization={"axes": [{"name": "period", "step": 1.0}]}
        )
        argv = _argv(
            candidate_id="cand_unusable_config",
            db_path=rtb_db_path,
            config_path=config_path,
            workspace_root=workspace_root,
        )

        document, exit_code = orchestrator_main._drive(argv)

        assert document["kind"] == "REFUSED"
        assert exit_code == 5

        conn = db.connect(rtb_db_path)
        try:
            assert conn.execute("SELECT COUNT(*) FROM strategies").fetchone()[0] == 0
            assert CampaignRobustnessConfigRepository(conn).get(campaign.id) is None
        finally:
            conn.close()


def test_orchestrator_facade_and_bootstrap_preflight_compatibility() -> None:
    import rtb.orchestrator as orchestrator
    from rtb.orchestrator import bootstrap, driver, preflight

    expected_exports = {
        "NONRETRYABLE_INCONCLUSIVE",
        "RETRYABLE",
        "CandidateArtifacts",
        "AutonomousDeps",
        "AutonomousOutcome",
        "AutonomousOutcomeKind",
        "AutonomousRequest",
        "CandidateDriveInput",
        "HandoffConflictError",
        "InputBindingError",
        "OrchestratorError",
        "OutcomeKind",
        "PipelineConfigs",
        "PipelineOutcome",
        "RetryPolicy",
        "TesterDeps",
        "UnsupportedEntryStateError",
        "UnusableRobustnessConfigError",
        "default_oos_criterion",
        "run_candidate_pipeline",
        "run_autonomous_design_pipeline",
        "verify_robustness_config_usable",
    }
    assert set(orchestrator.__all__) == expected_exports
    assert all(getattr(orchestrator, name) is not None for name in expected_exports)
    assert bootstrap.resolve_pipeline_jobs_root is preflight.resolve_pipeline_jobs_root
    assert bootstrap.ConfigLoadError is preflight.ConfigLoadError
    assert driver.verify_robustness_config_usable is preflight.verify_robustness_config_usable


def test_typed_screening_insufficient_evidence_is_exit_four_not_a_technical_failure() -> None:
    """A typed screening stop reaches the launcher's exit-4 document, unretried.

    Everything in the chain below is production code -- the driver's 3-way
    retry classification, the launcher's document/exit-code mapper and the
    operator-jobs native-outcome classifier -- with three faked boundaries: the
    pipeline STEP (it raises the gate's real typed error instead of dispatching
    MT5), the retry policy, and the campaign/strategy rows that
    `run_candidate_pipeline()` would read (`strategy=None`). No MT5, no SDK, no
    terminal, no operational database. This proves the TYPE -> stdout document
    -> mission classifier wire; it is NOT a claim that the whole native program
    was reproduced end to end.

    This is a POSITIVE CONTROL and it is expected to hold on the base revision
    as well: `NoSelectablePointError` was already a member of
    `NONRETRYABLE_INCONCLUSIVE`. The RED half of this phase lives in
    `test_screening_metric_rejection.py`, which proves the screening guard
    actually RAISES that type instead of a plain `ValueError`.
    """
    from rtb.operator_jobs.native_outcome import classify_native_inconclusive
    from rtb.optimization.errors import NoSelectablePointError
    from rtb.orchestrator.bootstrap import outcome_to_document
    from rtb.orchestrator.models import RetryPolicy, TerminalRetryDisposition

    attempts: list[int] = []

    def step() -> None:
        attempts.append(1)
        raise NoSelectablePointError("screening grid is not a sufficiently measured finite loss")

    with pytest.raises(driver._InconclusiveStop) as stopped:
        driver._run_with_retry(step, RetryPolicy(max_attempts=3))

    # A deterministic evidence shortage is never retried on its own.
    assert len(attempts) == 1
    assert stopped.value.attempts == 1
    assert stopped.value.terminal_retry_disposition is TerminalRetryDisposition.NONRETRYABLE
    assert "NoSelectablePointError" in stopped.value.failure

    # The driver's own `except _InconclusiveStop` construction, field for field.
    outcome = PipelineOutcome(
        kind=OutcomeKind.INCONCLUSIVE,
        final_state="BACKTESTED",
        stopped_at="OPTIMIZED",
        failure=stopped.value.failure,
        attempts=stopped.value.attempts,
        terminal_retry_disposition=stopped.value.terminal_retry_disposition,
    )
    document, exit_code = outcome_to_document(
        outcome,
        candidate_id="cand_typed_insufficient",
        campaign_id="camp_typed_insufficient",
        strategy=None,
        max_attempts=3,
    )

    assert (document["kind"], exit_code) == ("INCONCLUSIVE", 4)
    assert document["retry_hint"] == "retry-will-not-help"
    assert document["stopped_at"] == "OPTIMIZED"
    assert document["failure"] == stopped.value.failure

    # For its exact subject the emitted document IS typed insufficient evidence.
    native = classify_native_inconclusive(
        state="failed",
        exit_code=exit_code,
        stdout=json.dumps(document),
        candidate_id="cand_typed_insufficient",
        campaign_id="camp_typed_insufficient",
    )
    assert native is not None
    assert "NoSelectablePointError" in native.detail

    # ... while a technical (exit-1) job is never read as insufficient evidence,
    assert classify_native_inconclusive(
        state="failed",
        exit_code=1,
        stdout=json.dumps(document),
        candidate_id="cand_typed_insufficient",
        campaign_id="camp_typed_insufficient",
    ) is None

    # ... and an unknown program error is still NOT translated: it propagates
    # unchanged out of the retry classification, where the launcher's own
    # catch-all reports `FAILED`/exit 1 as the technical failure it is.
    def unknown_step() -> None:
        raise ValueError("unknown program failure")

    with pytest.raises(ValueError, match="unknown program failure"):
        driver._run_with_retry(unknown_step, RetryPolicy(max_attempts=3))


# ---------------------------------------------------------------------------
# `_drive()`/`main()` integration -- refusal ordering, stdout purity, exit
# codes (tasks 5.5, 6.4, 8.1, 8.2, 8.4)
# ---------------------------------------------------------------------------


# Spec requirement "Refusal Ordering" items 1-8, in order. The ONLY
# durable write among these is `_resolve_identity` (`register()` owns its
# own `BEGIN IMMEDIATE`/`COMMIT`), so it MUST come last: every step above
# it can refuse while leaving the database untouched.
#
# `_compose_artifacts` and `_compose_usage` used to sit AFTER
# `_resolve_identity`. They are a pure `is_file()` check and a pure clock
# comparison respectively, and both can refuse -- so a refusal from either
# exited 5 ("no side effect occurred", per the spec's own definition)
# after a magic number had already been permanently allocated. Moving them
# above the write is what `test_missing_artifact_refuses_before_the_
# identity_write` pins; this tuple is the ordering half of the same
# guarantee.
#
# `_stage_artifacts` (change `orchestrator-candidate-staging`) sits
# between `_compose_usage` and `_resolve_identity` for the identical
# reason: it can refuse (`CandidateStagingError`) with no durable write
# of its own, so it must precede the write too.
#
# `_verify_robustness_config` (change
# `campaign-robustness-config-preflight`) sits directly after
# `_verify_campaign_config` for the same reason once more, and for a
# second one specific to it: the write it must precede is not only this
# launcher's `_resolve_identity`, but `run_candidate_pipeline()`'s own
# write-once pin of the robustness config. Refusing here keeps a config
# that provably cannot build this candidate's grids from ever becoming
# the campaign's canonical one.
_PREFLIGHT_STEPS = (
    "_preflight_db_path",
    "_load_registry",
    "_approve",
    "_preflight_professional_evidence_authority",
    "_connect_db",
    "_resolve_candidate",
    "_resolve_campaign",
    "_resolve_design",
    "_check_entry_state",
    "_load_configs",
    "_verify_campaign_config",
    "_verify_robustness_config",
    "_compose_artifacts",
    "_compose_usage",
    "_stage_artifacts",
    "_resolve_identity",
)


def _spy(monkeypatch: pytest.MonkeyPatch, name: str, call_order: list[str]) -> None:
    original = getattr(orchestrator_main, name)

    def _wrapped(*args: object, **kwargs: object) -> object:
        call_order.append(name)
        return original(*args, **kwargs)

    monkeypatch.setattr(orchestrator_main, name, _wrapped)


class TestDriveFullRefusalOrdering:
    def test_every_preflight_step_runs_in_spec_order_before_dispatch(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign, candidate, workspace_root = _seeded_generated_candidate(
            rtb_db_path, tmp_path, candidate_id="cand_order"
        )
        _patch_registry(monkeypatch, _registry(_terminal_config(Mode.RESEARCH, "research_01")))
        # `_approve()`'s own `research_prefix` guard is real here (never
        # CLI-overridable), so the terminal path stays the fixed
        # `_RESEARCH_TREE` constant. `_stage_artifacts` -- one of the
        # real, un-mocked `_PREFLIGHT_STEPS` this test spies on -- would
        # otherwise genuinely copy into `C:/MT5/Research-01`, a REAL
        # terminal installation on a dev box; faking the underlying
        # `bootstrap.stage_candidate_artifacts()` call keeps this a pure
        # unit test while still proving `_stage_artifacts` runs, in
        # order, via the spy above.
        monkeypatch.setattr(
            orchestrator_main, "stage_candidate_artifacts", _fake_stage_candidate_artifacts
        )

        call_order: list[str] = []
        for step in _PREFLIGHT_STEPS:
            _spy(monkeypatch, step, call_order)

        fake_outcome = PipelineOutcome(kind=OutcomeKind.APPROVED, final_state="APPROVED_FOR_DEMO")
        dispatched: dict[str, object] = {}
        drive_roots: list[Path] = []
        original_drive_candidate = orchestrator_main.drive_candidate

        def _capture_drive_root(conn, drive_input, **kwargs):
            drive_roots.append(drive_input.workspace_root)
            return original_drive_candidate(conn, drive_input, **kwargs)

        monkeypatch.setattr(orchestrator_main, "drive_candidate", _capture_drive_root)

        def _fake_run_candidate_pipeline(conn, **kwargs):
            call_order.append("run_candidate_pipeline")
            dispatched.update(kwargs)
            return fake_outcome

        monkeypatch.setattr(
            orchestrator_main, "run_candidate_pipeline", _fake_run_candidate_pipeline
        )

        config_path = _write_config_file(tmp_path)
        argv = _argv(
            candidate_id=candidate.candidate_id,
            db_path=rtb_db_path,
            config_path=config_path,
            workspace_root=workspace_root,
        )

        document, exit_code = orchestrator_main._drive(argv)

        assert call_order == [*_PREFLIGHT_STEPS, "run_candidate_pipeline"]
        assert dispatched["tick_pin_terminal_dir"] == _DECLARED_TICK_SOURCE
        assert drive_roots == [workspace_root]
        assert document["kind"] == "APPROVED"
        assert exit_code == 0

    def test_omitted_workspace_root_uses_generation_default_for_the_entire_drive(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _campaign, candidate, workspace_root = _seeded_generated_candidate(
            rtb_db_path, tmp_path, candidate_id="cand_default_workspace"
        )
        monkeypatch.setattr(orchestrator_main, "DEFAULT_WORKSPACE_ROOT", workspace_root)
        _patch_registry(monkeypatch, _registry(_terminal_config(Mode.RESEARCH, "research_01")))
        monkeypatch.setattr(
            orchestrator_main, "stage_candidate_artifacts", _fake_stage_candidate_artifacts
        )
        drive_roots: list[Path] = []
        original_drive_candidate = orchestrator_main.drive_candidate

        def _capture_drive_root(conn, drive_input, **kwargs):
            drive_roots.append(drive_input.workspace_root)
            return original_drive_candidate(conn, drive_input, **kwargs)

        monkeypatch.setattr(orchestrator_main, "drive_candidate", _capture_drive_root)

        def _fake_run_candidate_pipeline(conn, **kwargs):
            return PipelineOutcome(kind=OutcomeKind.APPROVED, final_state="APPROVED_FOR_DEMO")

        monkeypatch.setattr(
            orchestrator_main, "run_candidate_pipeline", _fake_run_candidate_pipeline
        )

        document, exit_code = orchestrator_main._drive(
            _argv(
                candidate_id=candidate.candidate_id,
                db_path=rtb_db_path,
                config_path=_write_config_file(tmp_path),
            )
        )

        assert drive_roots == [workspace_root]
        assert document["kind"] == "APPROVED"
        assert exit_code == 0

    def test_unknown_candidate_id_refuses_with_zero_writes_downstream(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _patch_registry(monkeypatch, _registry(_terminal_config(Mode.RESEARCH, "research_01")))
        call_order: list[str] = []
        for step in _PREFLIGHT_STEPS:
            _spy(monkeypatch, step, call_order)

        def _must_not_be_called(conn, **kwargs):
            raise AssertionError("run_candidate_pipeline must never be called")

        monkeypatch.setattr(orchestrator_main, "run_candidate_pipeline", _must_not_be_called)

        config_path = _write_config_file(tmp_path)
        argv = _argv(
            candidate_id="does-not-exist", db_path=rtb_db_path, config_path=config_path
        )

        document, exit_code = orchestrator_main._drive(argv)

        assert call_order == [
            "_preflight_db_path",
            "_load_registry",
            "_approve",
            "_preflight_professional_evidence_authority",
            "_connect_db",
            "_resolve_candidate",
        ]
        assert document["kind"] == "REFUSED"
        assert document["campaign_id"] is None
        assert exit_code == 5

        # No stray strategies/candidates row from this refused invocation.
        conn = db.connect(rtb_db_path)
        assert conn.execute("SELECT COUNT(*) FROM strategies").fetchone()[0] == 0

    def test_audit_readonly_terminal_refused_before_db_connect_zero_calls(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Task 5.5: a non-research terminal is refused before
        `db.connect()` is ever called -- a spy asserting zero calls,
        never merely 'the outcome looks refused'."""
        _patch_registry(
            monkeypatch, _registry(_terminal_config(Mode.AUDIT_READONLY, "darwinex_demo"))
        )
        connect_calls: list[object] = []

        def _spy_connect_db(path):
            connect_calls.append(path)
            raise AssertionError("_connect_db must never be called for a refused terminal")

        monkeypatch.setattr(orchestrator_main, "_connect_db", _spy_connect_db)

        config_path = _write_config_file(tmp_path)
        argv = _argv(
            candidate_id="cand_x",
            db_path=rtb_db_path,
            config_path=config_path,
            terminal_id="darwinex_demo",
        )

        document, exit_code = orchestrator_main._drive(argv)

        assert connect_calls == []
        assert document["kind"] == "REFUSED"
        assert "darwinex_demo" in document["failure"]
        assert exit_code == 5

    def test_profile_bound_corrupt_local_authority_refuses_before_mutating_db_connect(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign, candidate, workspace_root = _seeded_generated_candidate(
            rtb_db_path, tmp_path, candidate_id="cand_missing_authority"
        )
        conn = db.connect(rtb_db_path)
        conn.execute(
            "INSERT INTO tester_execution_profiles "
            "(schema_version,model,profile_json,profile_sha256,recorded_at_utc) "
            "VALUES (2,4,'{}',?,'now')",
            ("a" * 64,),
        )
        profile_id = conn.execute("SELECT id FROM tester_execution_profiles").fetchone()[0]
        conn.execute(
            "INSERT INTO campaign_execution_profiles "
            "(campaign_id,profile_id,recorded_at_utc) VALUES (?,?,?)",
            (campaign.id, profile_id, "now"),
        )
        conn.close()
        monkeypatch.delenv("RTB_PROFESSIONAL_EVIDENCE_KEY", raising=False)
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        authority_path = (
            tmp_path / "RTB-MT5" / "professional-evidence-authority-v1.json"
        )
        authority_path.parent.mkdir()
        authority_path.write_text("{}", encoding="utf-8")
        _patch_registry(monkeypatch, _registry(_terminal_config(Mode.RESEARCH, "research_01")))
        connect_calls: list[Path] = []

        def _mutating_connect_must_not_run(path: Path):
            connect_calls.append(path)
            raise AssertionError("migration-capable _connect_db must not run")

        monkeypatch.setattr(orchestrator_main, "_connect_db", _mutating_connect_must_not_run)

        document, exit_code = orchestrator_main._drive(
            _argv(
                candidate_id=candidate.candidate_id,
                db_path=rtb_db_path,
                config_path=_write_config_file(tmp_path),
                workspace_root=workspace_root,
            )
        )

        assert connect_calls == []
        assert document["kind"] == "REFUSED"
        assert "corrupt or unreadable" in document["failure"]
        assert exit_code == 5

    def test_unsupported_entry_state_refuses_no_strategies_row_no_dispatch(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Spec scenario 'A terminal-state candidate is refused before
        any write' (task 7.5(a))."""
        conn = db.connect(rtb_db_path)
        campaign = _make_campaign(conn)
        generated = _make_candidate_at_generated(
            conn, campaign=campaign, candidate_id="cand_rejected_entry"
        )
        # The design binds while the candidate is GENERATED (a schema
        # trigger requires this) -- the candidate is rejected AFTERWARD,
        # mirroring a real GENERATED -> CANDIDATE_REJECTED compile-failure
        # edge (states.py's own legal transition table).
        _register_design(
            conn, campaign=campaign, candidate=generated, design_id="design_rej",
            strategy_id="strat_rej",
        )
        machine.transition(
            conn,
            campaign=campaign,
            candidate=generated,
            target_state=CandidateState.CANDIDATE_REJECTED,
            now_utc="2020-01-02T00:00:00Z",
            usage=_SAFE_USAGE,
        )
        conn.close()
        _patch_registry(monkeypatch, _registry(_terminal_config(Mode.RESEARCH, "research_01")))

        def _must_not_be_called(*args, **kwargs):
            raise AssertionError("must not be called for a refused entry state")

        monkeypatch.setattr(orchestrator_main, "_resolve_identity", _must_not_be_called)
        monkeypatch.setattr(orchestrator_main, "run_candidate_pipeline", _must_not_be_called)

        config_path = _write_config_file(tmp_path)
        argv = _argv(
            candidate_id="cand_rejected_entry", db_path=rtb_db_path, config_path=config_path
        )

        document, exit_code = orchestrator_main._drive(argv)

        assert document["kind"] == "REFUSED"
        assert "CANDIDATE_REJECTED" in document["failure"]
        assert exit_code == 5

        conn = db.connect(rtb_db_path)
        assert conn.execute("SELECT COUNT(*) FROM strategies").fetchone()[0] == 0

    def test_missing_artifact_refuses_before_the_identity_write(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Spec scenario 'A missing compiled artifact is refused before the
        identity write'.

        REGRESSION GUARD. `_compose_artifacts()` used to run AFTER
        `_resolve_identity()`, so this refusal exited 5 -- which the spec
        defines as "no side effect occurred" -- with a magic number already
        durably committed by `register()`'s own transaction. The lie was
        not merely cosmetic: a re-invocation corrected to the intended
        `--symbol`/`--period` was then refused with `IdentityMismatchError`
        against the row the FAILED run had left behind.

        Asserting only on the exit code would not catch a regression here,
        because the exit code was already 5 when the bug was present. The
        `strategies` count is what makes the ordering load-bearing.
        """
        campaign, candidate, workspace_root = _seeded_generated_candidate(
            rtb_db_path, tmp_path, candidate_id="cand_missing_artifact"
        )
        # Point the launcher at a workspace that exists but holds no `.mq5`
        # -- the realistic operator error (a stale or mistyped
        # `--workspace-root`), not a synthetic unreadable path.
        empty_workspace = tmp_path / "empty_generation"
        empty_workspace.mkdir()
        _patch_registry(monkeypatch, _registry(_terminal_config(Mode.RESEARCH, "research_01")))

        def _must_not_be_called(*args, **kwargs):
            raise AssertionError("must not be called when the artifact preflight refuses")

        monkeypatch.setattr(orchestrator_main, "run_candidate_pipeline", _must_not_be_called)

        config_path = _write_config_file(tmp_path)
        argv = _argv(
            candidate_id="cand_missing_artifact",
            db_path=rtb_db_path,
            config_path=config_path,
            workspace_root=empty_workspace,
        )

        document, exit_code = orchestrator_main._drive(argv)

        assert document["kind"] == "REFUSED"
        assert exit_code == 5

        conn = db.connect(rtb_db_path)
        try:
            assert conn.execute("SELECT COUNT(*) FROM strategies").fetchone()[0] == 0
        finally:
            conn.close()

    def test_contradicting_config_refuses_before_magic_number_allocation(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from rtb.campaign.robustness_config_store import (
            canonical_config_json,
            canonical_monte_carlo_json,
        )
        from rtb.orchestrator.bootstrap import load_pipeline_configs
        from rtb.storage.campaigns import CampaignRobustnessConfigRepository

        campaign, candidate, workspace_root = _seeded_generated_candidate(
            rtb_db_path, tmp_path, candidate_id="cand_config_mismatch"
        )
        conn = db.connect(rtb_db_path)
        first = load_pipeline_configs(_VALID_CONFIG)
        CampaignRobustnessConfigRepository(conn).put_once(
            campaign.id,
            walk_forward_json=canonical_config_json(first.walk_forward),
            sensitivity_json=canonical_config_json(first.sensitivity),
            monte_carlo_json=canonical_monte_carlo_json(first.monte_carlo),
            optimization_json=canonical_config_json(first.optimization),
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        conn.close()
        _patch_registry(monkeypatch, _registry(_terminal_config(Mode.RESEARCH, "research_01")))

        def _must_not_be_called(*args, **kwargs):
            raise AssertionError("must not be called on a config mismatch")

        monkeypatch.setattr(orchestrator_main, "_resolve_identity", _must_not_be_called)
        monkeypatch.setattr(orchestrator_main, "run_candidate_pipeline", _must_not_be_called)

        config_path = _write_config_file(tmp_path, monte_carlo={"per_trade_cost": 999.0})
        argv = _argv(
            candidate_id="cand_config_mismatch",
            db_path=rtb_db_path,
            config_path=config_path,
            workspace_root=workspace_root,
        )

        document, exit_code = orchestrator_main._drive(argv)

        assert document["kind"] == "REFUSED"
        assert "disagrees" in document["failure"]
        assert exit_code == 5

        conn = db.connect(rtb_db_path)
        assert conn.execute("SELECT COUNT(*) FROM strategies").fetchone()[0] == 0


# ---------------------------------------------------------------------------
# Stdout purity + exit-code taxonomy across every reachable outcome class
# (task 8.2, spec D8/D7)
# ---------------------------------------------------------------------------


class TestOutcomeClassMapping:
    def _run(
        self,
        rtb_db_path: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        candidate_id: str,
        run_candidate_pipeline_fake,
        stage_candidate_artifacts_fake=_fake_stage_candidate_artifacts,
    ) -> tuple[dict[str, object], int]:
        _campaign, candidate, workspace_root = _seeded_generated_candidate(
            rtb_db_path, tmp_path, candidate_id=candidate_id
        )
        _patch_registry(monkeypatch, _registry(_terminal_config(Mode.RESEARCH, "research_01")))
        # Fakes the underlying staging call -- see `_fake_stage_
        # candidate_artifacts`'s own docstring: this test already fakes
        # `run_candidate_pipeline` below, so it does not care about real
        # terminal-tree staging, and must not touch `_RESEARCH_TREE` for
        # real. `stage_candidate_artifacts_fake` defaults to the no-op
        # fake but can be overridden (e.g. to simulate a teardown
        # failure).
        monkeypatch.setattr(
            orchestrator_main, "stage_candidate_artifacts", stage_candidate_artifacts_fake
        )
        monkeypatch.setattr(
            orchestrator_main, "run_candidate_pipeline", run_candidate_pipeline_fake
        )
        config_path = _write_config_file(tmp_path)
        argv = _argv(
            candidate_id=candidate.candidate_id,
            db_path=rtb_db_path,
            config_path=config_path,
            workspace_root=workspace_root,
        )
        return orchestrator_main._drive(argv)

    def test_approved_exits_zero(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        document, exit_code = self._run(
            rtb_db_path, tmp_path, monkeypatch,
            candidate_id="cand_approved",
            run_candidate_pipeline_fake=lambda conn, **kw: PipelineOutcome(
                kind=OutcomeKind.APPROVED, final_state="APPROVED_FOR_DEMO"
            ),
        )
        assert document["kind"] == "APPROVED"
        assert exit_code == 0
        assert "retry_hint" not in document

    def test_rejected_by_gate_exits_three_never_one(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        document, exit_code = self._run(
            rtb_db_path, tmp_path, monkeypatch,
            candidate_id="cand_rejected_gate",
            run_candidate_pipeline_fake=lambda conn, **kw: PipelineOutcome(
                kind=OutcomeKind.REJECTED_BY_GATE,
                final_state="CANDIDATE_REJECTED",
                failure="walk-forward gate failed",
            ),
        )
        assert document["kind"] == "REJECTED_BY_GATE"
        assert exit_code == 3
        assert exit_code not in (1,)

    def test_inconclusive_exits_four_and_carries_retry_hint(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        document, exit_code = self._run(
            rtb_db_path, tmp_path, monkeypatch,
            candidate_id="cand_inconclusive",
            run_candidate_pipeline_fake=lambda conn, **kw: PipelineOutcome(
                kind=OutcomeKind.INCONCLUSIVE,
                final_state="BACKTESTED",
                failure="BacktestError(...)",
                attempts=2,
            ),
        )
        assert document["kind"] == "INCONCLUSIVE"
        assert exit_code == 4
        assert "retry_hint" in document
        assert document["retry_hint"] == "retry-may-help"

    def test_typed_screening_stop_reaches_the_launcher_as_a_native_exit_four(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A typed screening stop survives the REAL `_drive()` as exit 4.

        `run_candidate_pipeline()` is the one faked boundary (this file's own
        scope -- see the module docstring), and it fakes only its STEP: it runs
        the REAL `_run_with_retry()` over a step that raises the gate's own
        typed error and translates the resulting stop the way the driver's own
        `except _InconclusiveStop` does. Everything around it is production
        code -- `_drive()`'s preflight, the durable reads, the document
        mapper and the operator-jobs classifier -- against a TEMP database. No
        MT5, no SDK, no terminal, no operational database.
        """
        from rtb.operator_jobs.native_outcome import classify_native_inconclusive
        from rtb.optimization.errors import NoSelectablePointError
        from rtb.orchestrator.models import RetryPolicy

        def pipeline(_conn, **_kwargs) -> PipelineOutcome:
            def step() -> None:
                raise NoSelectablePointError(
                    "screening grid is not a sufficiently measured finite loss"
                )

            try:
                driver._run_with_retry(step, RetryPolicy(max_attempts=3))
            except driver._InconclusiveStop as stop:
                return PipelineOutcome(
                    kind=OutcomeKind.INCONCLUSIVE,
                    final_state="BACKTESTED",
                    stopped_at="OPTIMIZED",
                    failure=stop.failure,
                    attempts=stop.attempts,
                    terminal_retry_disposition=stop.terminal_retry_disposition,
                )
            raise AssertionError("a typed screening stop must not complete a step")

        document, exit_code = self._run(
            rtb_db_path, tmp_path, monkeypatch,
            candidate_id="cand_screening_insufficient",
            run_candidate_pipeline_fake=pipeline,
        )

        assert document["kind"] == "INCONCLUSIVE"
        assert exit_code == 4
        assert document["retry_hint"] == "retry-will-not-help"
        assert "NoSelectablePointError" in document["failure"]
        # The mission projection reads the same subject ids off the persisted
        # operator-job row; here they come from the launcher's own document.
        native = classify_native_inconclusive(
            state="failed", exit_code=exit_code, stdout=json.dumps(document),
            candidate_id=document["candidate_id"], campaign_id=document["campaign_id"],
        )
        assert native is not None
        assert "NoSelectablePointError" in native.detail

    def test_unclassified_exception_from_dispatch_is_failed_exit_one(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _raise(conn, **kw):
            raise sqlite3.IntegrityError("simulated invariant violation")

        document, exit_code = self._run(
            rtb_db_path, tmp_path, monkeypatch,
            candidate_id="cand_failed",
            run_candidate_pipeline_fake=_raise,
        )
        assert document["kind"] == "FAILED"
        assert exit_code == 1
        assert "retry_hint" not in document
        assert "IntegrityError" in document["failure"]

    def test_approval_evidence_fault_is_named_not_a_bare_repr(
        self,
        rtb_db_path: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Change `flow-minting-lineage-strategy-id`, DELIVERABLE 4.
        The approval gate's evidence-integrity refusal used to reach
        stdout as a bare `repr(exc)` out of the broad `except Exception`
        -- the launcher's "genuine unclassified failure" bucket -- so the
        one document an operator (a machine) parses said nothing about
        WHAT kind of fault it was. It is now named explicitly."""
        error = IncompleteApprovalEvidenceError(
            "candidate 'c' lineage_strategy_id (None) does not match strategy 's'"
        )

        def _raise(conn, **kw):
            raise error

        document, exit_code = self._run(
            rtb_db_path, tmp_path, monkeypatch,
            candidate_id=f"cand_evidence_{type(error).__name__}",
            run_candidate_pipeline_fake=_raise,
        )

        assert document["kind"] == "FAILED"
        assert exit_code == 1
        assert "approval-evidence integrity fault" in document["failure"]
        assert type(error).__name__ in document["failure"]
        assert str(error) in document["failure"]
        assert "retry_hint" not in document

    def test_candidate_ownership_is_not_labelled_an_approval_evidence_fault(
        self,
        rtb_db_path: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Judgment Day round 1, confirmed independently by both judges:
        `_EVIDENCE_INTEGRITY_ERRORS` matches by exception TYPE across the
        whole call tree, never by which function raised it.
        `CandidateOwnershipError` is raised on the same
        `candidate.campaign_id != campaign.id` predicate by the
        optimization, walk-forward, sensitivity and Monte Carlo gates and
        by `machine.py`/`service.py` -- all reachable from inside
        `run_candidate_pipeline()`. Listing it would have reported an
        ownership fault raised at, say, the optimization gate as an
        "approval-evidence integrity fault", misattributing its origin.

        It still lands in `FAILED`/exit 1 (the broad handler it always
        used), which is what the sibling test above pins -- this one pins
        only that it is not given the approval gate's LABEL."""

        def _raise(conn, **kw):
            raise CandidateOwnershipError(
                "candidate 'c' belongs to campaign row id 9, not campaign 'k'"
            )

        document, exit_code = self._run(
            rtb_db_path, tmp_path, monkeypatch,
            candidate_id="cand_ownership_not_approval",
            run_candidate_pipeline_fake=_raise,
        )

        assert document["kind"] == "FAILED"
        assert exit_code == 1
        assert "approval-evidence integrity fault" not in document["failure"]
        assert "CandidateOwnershipError" in document["failure"]

    @pytest.mark.parametrize(
        "error",
        [
            IncompleteApprovalEvidenceError("missing evidence"),
            CandidateOwnershipError("wrong campaign"),
        ],
        ids=["incomplete_approval_evidence", "candidate_ownership"],
    )
    def test_approval_evidence_faults_stay_failed_never_rejected_by_gate(
        self,
        rtb_db_path: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        error: Exception,
    ) -> None:
        """The DECISION half of DELIVERABLE 4, pinned so a later
        "tidy-up" cannot quietly reclassify these as a normal outcome.
        `freeze_approved_package()` computes no pass/fail criterion of
        its own -- it either freezes or raises -- so there is no
        "candidate did not earn approval" outcome available at that
        gate. Exit `3`/`REJECTED_BY_GATE` is documented as a NORMAL,
        non-error result; filing an evidence-integrity fault there would
        hide a real problem behind the one outcome an operator is told
        not to investigate."""

        def _raise(conn, **kw):
            raise error

        document, exit_code = self._run(
            rtb_db_path, tmp_path, monkeypatch,
            candidate_id=f"cand_not_rejected_{type(error).__name__}",
            run_candidate_pipeline_fake=_raise,
        )

        assert document["kind"] != "REJECTED_BY_GATE"
        assert exit_code != 3
        assert exit_code == 1

    def test_argument_shape_error_is_the_one_case_with_no_json(self) -> None:
        with pytest.raises(SystemExit) as exc_info:
            orchestrator_main._parse_args(["--candidate-id", "x"])  # missing required flags

        assert exc_info.value.code == 2

    def test_staging_teardown_failure_after_success_does_not_change_the_outcome(
        self,
        rtb_db_path: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Bounded fix (change `orchestrator-candidate-staging`, FIX 2):
        `run_candidate_pipeline()` already returned a durable `APPROVED`
        outcome before the staging teardown ever runs. A teardown
        failure (simulated here by `_fake_stage_candidate_artifacts_
        teardown_failure`, standing in for a transiently locked staged
        file) must be logged, but must NOT be swallowed by the broad
        `except Exception` handler and reclassified as `FAILED` -- that
        would misreport an outcome the pipeline already committed."""
        with caplog.at_level("ERROR", logger="rtb.orchestrator"):
            document, exit_code = self._run(
                rtb_db_path, tmp_path, monkeypatch,
                candidate_id="cand_teardown_failure",
                run_candidate_pipeline_fake=lambda conn, **kw: PipelineOutcome(
                    kind=OutcomeKind.APPROVED, final_state="APPROVED_FOR_DEMO"
                ),
                stage_candidate_artifacts_fake=_fake_stage_candidate_artifacts_teardown_failure,
            )

        assert document["kind"] == "APPROVED"
        assert exit_code == 0
        assert "staging teardown failed" in caplog.text
        assert "cand_teardown_failure" in caplog.text

    def test_staging_teardown_failure_during_the_drive_still_propagates(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The other side of the same fix: a teardown failure is only
        outcome-preserving AFTER `run_candidate_pipeline()` has already
        returned. If the failure happens instead because
        `run_candidate_pipeline()` itself raised (a failure DURING the
        drive), the exception must still propagate through the `with`
        statement's own implicit teardown and be reported as `FAILED`,
        exactly as before this fix -- over-correcting into ALWAYS
        preserving the outcome would hide a real failure."""

        def _raise(conn, **kw):
            raise sqlite3.IntegrityError("simulated invariant violation")

        document, exit_code = self._run(
            rtb_db_path, tmp_path, monkeypatch,
            candidate_id="cand_drive_failure",
            run_candidate_pipeline_fake=_raise,
            stage_candidate_artifacts_fake=_fake_stage_candidate_artifacts_teardown_failure,
        )

        assert document["kind"] == "FAILED"
        assert exit_code == 1
        assert "IntegrityError" in document["failure"]


class TestMainStdoutPurity:
    def test_refused_outcome_emits_exactly_one_json_document_on_stdout(
        self,
        rtb_db_path: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _patch_registry(monkeypatch, _registry(_terminal_config(Mode.RESEARCH, "research_01")))
        config_path = _write_config_file(tmp_path)
        argv = _argv(
            candidate_id="does-not-exist", db_path=rtb_db_path, config_path=config_path
        )

        with pytest.raises(SystemExit) as exc_info:
            orchestrator_main.main(argv)

        assert exc_info.value.code == 5
        out = capsys.readouterr().out
        lines = [line for line in out.splitlines() if line.strip()]
        assert len(lines) == 1
        document = json.loads(lines[0])
        assert document["kind"] == "REFUSED"

    def test_approved_outcome_emits_exactly_one_json_document_on_stdout(
        self,
        rtb_db_path: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        campaign, candidate, workspace_root = _seeded_generated_candidate(
            rtb_db_path, tmp_path, candidate_id="cand_stdout_approved"
        )
        _patch_registry(monkeypatch, _registry(_terminal_config(Mode.RESEARCH, "research_01")))
        # Fakes the underlying staging call -- see `_fake_stage_
        # candidate_artifacts`'s own docstring.
        monkeypatch.setattr(
            orchestrator_main, "stage_candidate_artifacts", _fake_stage_candidate_artifacts
        )
        monkeypatch.setattr(
            orchestrator_main,
            "run_candidate_pipeline",
            lambda conn, **kw: PipelineOutcome(
                kind=OutcomeKind.APPROVED, final_state="APPROVED_FOR_DEMO"
            ),
        )
        config_path = _write_config_file(tmp_path)
        argv = _argv(
            candidate_id=candidate.candidate_id,
            db_path=rtb_db_path,
            config_path=config_path,
            workspace_root=workspace_root,
        )

        with pytest.raises(SystemExit) as exc_info:
            orchestrator_main.main(argv)

        assert exc_info.value.code == 0
        out = capsys.readouterr().out
        lines = [line for line in out.splitlines() if line.strip()]
        assert len(lines) == 1
        document = json.loads(lines[0])
        assert document["kind"] == "APPROVED"
        assert document["strategy"] == {
            "strategy_id": "strat_001", "version": 1, "magic_number": 1,
        }


# ---------------------------------------------------------------------------
# Resume re-invocation reuses the persisted strategy identity (task 5.1
# scenario "Resume is a plain re-invocation with the same candidate id"),
# scoped honestly to what THIS launcher owns: identity reuse, never a
# claim about the driver's own mid-chain dispatch resume (that is
# `test_orchestrator_driver.py`'s own scope).
# ---------------------------------------------------------------------------


class TestResumeReusesIdentity:
    def test_second_invocation_reuses_the_same_magic_number_no_reregister(
        self, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign, candidate, workspace_root = _seeded_generated_candidate(
            rtb_db_path, tmp_path, candidate_id="cand_resume"
        )
        _patch_registry(monkeypatch, _registry(_terminal_config(Mode.RESEARCH, "research_01")))
        # Fakes the underlying staging call -- see `_fake_stage_
        # candidate_artifacts`'s own docstring. Both `_drive()` calls
        # below reuse the same fake.
        monkeypatch.setattr(
            orchestrator_main, "stage_candidate_artifacts", _fake_stage_candidate_artifacts
        )
        fake_outcome = PipelineOutcome(kind=OutcomeKind.APPROVED, final_state="APPROVED_FOR_DEMO")
        monkeypatch.setattr(
            orchestrator_main, "run_candidate_pipeline", lambda conn, **kw: fake_outcome
        )
        config_path = _write_config_file(tmp_path)
        argv = _argv(
            candidate_id=candidate.candidate_id,
            db_path=rtb_db_path,
            config_path=config_path,
            workspace_root=workspace_root,
        )

        first_document, _first_exit = orchestrator_main._drive(argv)
        register_calls: list[object] = []
        original_register = StrategyRepository.register

        def _spy_register(self, **kwargs):
            register_calls.append(kwargs)
            return original_register(self, **kwargs)

        monkeypatch.setattr(StrategyRepository, "register", _spy_register)

        second_document, _second_exit = orchestrator_main._drive(argv)

        assert register_calls == []  # resume never re-registers
        assert first_document["strategy"] == second_document["strategy"]


# ---------------------------------------------------------------------------
# Safety (task 8.3): no new Capability, MODE_CAPABILITIES unchanged --
# a real-signal LITERAL pin, not a before/after snapshot (a snapshot taken
# after this test module already imported `rtb.orchestrator.__main__` at
# its own top would carry no signal -- the same trap
# `test_mcp_launcher.py`'s own module docstring documents and fixes for
# exactly this reason).
# ---------------------------------------------------------------------------


class TestSafetyNoNewCapability:
    def test_research_capability_set_is_exactly_pinned(self) -> None:
        assert MODE_CAPABILITIES[Mode.RESEARCH] == {
            Capability.READ_ACCOUNT,
            Capability.READ_HISTORY,
            Capability.READ_MARKET,
            Capability.COMPILE,
            Capability.BACKTEST,
            Capability.OPTIMIZE,
            Capability.AUTHOR_STRATEGY,
            Capability.VERIFY_STRATEGY,
            Capability.MINT_CANDIDATE,
            Capability.RESEARCH_WORKFLOW_READ,
            Capability.RESEARCH_WORKFLOW_WRITE,
            Capability.UNATTENDED_MISSION,
        }

    def test_audit_readonly_capability_set_is_exactly_pinned(self) -> None:
        assert MODE_CAPABILITIES[Mode.AUDIT_READONLY] == {
            Capability.READ_ACCOUNT,
            Capability.READ_HISTORY,
            Capability.READ_MARKET,
        }


class TestCampaignStatePreflight:
    """Change `audit-queue-hardening`.

    Nothing refused a drive against a campaign that was ALREADY closed
    when the launcher started: `_resolve_campaign()` reads the row
    including its `state` and never looked at it, and the whole
    `rtb/orchestrator` package referenced `CampaignState` nowhere. The
    `ACTIVE` requirement lived only inside each gate, which runs AFTER
    that step's real dispatch -- so such a drive burned the full
    optimization grid and durably pinned the robustness config before
    `CampaignClosedError` surfaced as a FAILED exit.

    That contradicted this module's own ordering principle: a refusal
    knowable before a write must happen before that write.
    """

    @pytest.mark.parametrize("closed_state", ["CAMPAIGN_REJECTED", "COMPLETED"])
    def test_a_closed_campaign_is_refused(
        self, tmp_path: Path, closed_state: str
    ) -> None:
        conn = db.connect(tmp_path / f"{closed_state}.db")
        campaign = _make_campaign(conn, campaign_id=f"camp_{closed_state.lower()}")
        closed = replace(campaign, state=closed_state)

        with pytest.raises(orchestrator_main._Refusal, match=closed_state):
            orchestrator_main._check_campaign_is_active(closed)

    def test_an_active_campaign_is_accepted(self, tmp_path: Path) -> None:
        """The discrimination half: a preflight that refused every
        campaign would pass the test above while blocking the whole
        product."""
        conn = db.connect(tmp_path / "active.db")
        campaign = _make_campaign(conn, campaign_id="camp_active")
        assert campaign.state == "ACTIVE"

        orchestrator_main._check_campaign_is_active(campaign)

    def test_the_refusal_names_the_state_so_an_operator_can_act(
        self, tmp_path: Path
    ) -> None:
        conn = db.connect(tmp_path / "named.db")
        campaign = _make_campaign(conn, campaign_id="camp_named")
        closed = replace(campaign, state="CAMPAIGN_REJECTED")

        with pytest.raises(orchestrator_main._Refusal) as excinfo:
            orchestrator_main._check_campaign_is_active(closed)

        message = str(excinfo.value)
        assert "camp_named" in message
        assert "CAMPAIGN_REJECTED" in message
        assert "ACTIVE" in message


def test_main_exits_cleanly_for_a_screening_pause_without_a_divergence_incident(
    rtb_db_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _campaign, candidate, workspace_root = _seeded_generated_candidate(
        rtb_db_path, tmp_path, candidate_id="cand_screening_pause"
    )
    _patch_registry(monkeypatch, _registry(_terminal_config(Mode.RESEARCH, "research_01")))
    monkeypatch.setattr(
        orchestrator_main, "stage_candidate_artifacts", _fake_stage_candidate_artifacts
    )
    monkeypatch.setattr(
        orchestrator_main,
        "run_candidate_pipeline",
        lambda conn, **kw: PipelineOutcome(
            kind=OutcomeKind.OPERATOR_DECISION_REQUIRED,
            final_state="OPTIMIZED",
            stopped_at="screening",
        ),
    )

    with pytest.raises(SystemExit) as excinfo:
        orchestrator_main.main(
            _argv(
                candidate_id=candidate.candidate_id,
                db_path=rtb_db_path,
                config_path=_write_config_file(tmp_path),
                workspace_root=workspace_root,
            )
        )

    assert excinfo.value.code == 0
    assert json.loads(capsys.readouterr().out)["kind"] == "OPERATOR_DECISION_REQUIRED"


def test_oos_promotion_policy_preflight_refuses_pinned_none_before_work(
    rtb_db_path: Path,
) -> None:
    from rtb.orchestrator.bootstrap import load_pipeline_configs

    conn = db.connect(rtb_db_path)
    try:
        campaign = _make_campaign(conn, campaign_id="oos-none")
        configs = load_pipeline_configs({**_VALID_CONFIG, "oos_promotion_policy": "professional"})
        with pytest.raises(orchestrator_main._Refusal) as captured:
            orchestrator_main._verify_campaign_config(conn, campaign, configs)
        assert "persisted none/v1" in str(captured.value)
        assert "supplied professional/v3" in str(captured.value)
    finally:
        conn.close()


def test_oos_promotion_policy_preflight_accepts_matching_professional_pin(
    rtb_db_path: Path,
) -> None:
    from rtb.orchestrator.bootstrap import load_pipeline_configs

    conn = db.connect(rtb_db_path)
    try:
        campaign = CampaignRepository(conn).create(
            campaign_id="oos-professional", spec_json="{}", limits=_LIMITS,
            train_start_utc="2020-01-01T00:00:00Z", train_end_utc="2021-01-01T00:00:00Z",
            validation_start_utc="2021-01-01T00:00:00Z", validation_end_utc="2021-06-01T00:00:00Z",
            oos_start_utc="2021-06-01T00:00:00Z", oos_end_utc="2022-01-01T00:00:00Z",
            created_at_utc="2020-01-01T00:00:00Z",
            oos_promotion_policy=OOSPromotionPolicy.calibrated_defaults(),
        )
        configs = load_pipeline_configs({**_VALID_CONFIG, "oos_promotion_policy": "professional"})
        orchestrator_main._verify_campaign_config(conn, campaign, configs)
    finally:
        conn.close()


@pytest.mark.parametrize("bound_kind", ("initial", "continuation", "recovery"))
def test_mission_reserver_accepts_only_exact_bound_lineages(
    monkeypatch: pytest.MonkeyPatch, bound_kind: str,
) -> None:
    """Initial, screening-continuation, and canonical recovery jobs are authenticated."""
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE unattended_missions(mission_id TEXT, state TEXT, expires_at_utc TEXT);
        CREATE TABLE unattended_mission_drive_bindings(mission_id TEXT, candidate_id INTEGER, operator_job_id TEXT);
        CREATE TABLE unattended_mission_campaign_bindings(mission_id TEXT, campaign_id INTEGER);
        CREATE TABLE unattended_mission_drive_continuations(mission_id TEXT, campaign_id INTEGER, candidate_id INTEGER, predecessor_operator_job_id TEXT, continuation_operator_job_id TEXT);
        CREATE TABLE operator_jobs(id TEXT, kind TEXT, action TEXT, state TEXT, owner_kind TEXT, owner_name TEXT, candidate_public_id TEXT, campaign_public_id TEXT, terminal_id TEXT, arguments_json TEXT, intent_sha256 TEXT, deadline_at_utc TEXT, idempotency_key TEXT);
        CREATE TABLE drive_recoveries(root_job_id TEXT, predecessor_job_id TEXT, successor_job_id TEXT, ordinal INTEGER, replacement_idempotency_key TEXT);
        CREATE TABLE operator_job_termination_records(job_id TEXT, activity_id TEXT, cause TEXT, termination_evidence TEXT, uncertainty TEXT, active_processes INTEGER);
        CREATE TABLE operator_job_tree_end_authorities(operator_job_id TEXT);
        CREATE TABLE professional_claim_releases(operator_job_id TEXT, attempt_id TEXT);
    """)
    conn.execute("INSERT INTO unattended_missions VALUES('mission', 'ACTIVE', '2099-01-01T00:00:00Z')")
    conn.execute("INSERT INTO unattended_mission_campaign_bindings VALUES('mission', 8)")
    conn.execute("INSERT INTO unattended_mission_drive_bindings VALUES('mission', 7, 'initial')")
    conn.execute("INSERT INTO unattended_mission_drive_continuations VALUES('mission',8,7,'initial','continuation')")
    for job_id, action in (("initial", "drive"), ("continuation", "drive"), ("recovery", "drive_recovery")):
        conn.execute(
            "INSERT INTO operator_jobs VALUES(?,?,?,'failed','windows-job','owner','candidate','campaign','research','[]','a','2099-01-01T00:00:00Z',?)",
            (job_id, "drive", action, job_id),
        )
    conn.execute("INSERT INTO drive_recoveries VALUES('continuation','continuation','recovery',1,'recovery')")
    job_id = {"initial": "initial", "continuation": "continuation", "recovery": "recovery"}[bound_kind]

    class Coordinator:
        def __init__(self, _conn: object) -> None:
            pass

        def reserve_execution_budget(self, *_args: object, **_kwargs: object) -> object:
            return type("Reservation", (), {"replayed": False})()

    monkeypatch.setattr("rtb.mission.MissionCoordinator", Coordinator)
    monkeypatch.setattr(
        "rtb.operator_jobs.progress.claim_attribution_from_environment", lambda: (job_id, "owner")
    )
    reserve = orchestrator_main._mission_execution_reserver(
        conn, mission_id="mission", candidate=type("Candidate", (), {"id": 7})(),
        campaign=type("Campaign", (), {"id": 8})(),
    )

    reserve("MODEL1", "exact-bound-drive")
    conn.close()


def test_early_mission_authority_reads_append_only_state_projection(
    rtb_db_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Recovery ACTIVE is effective even though base authorization remains immutable."""
    conn = db.connect(rtb_db_path)
    try:
        repository = MissionRepository(conn)
        mission = repository.authorize("a" * 64, "{}", "2099-01-01T00:01:00Z")
        repository.transition(
            mission.mission_id, MissionState.NEEDS_DECISION, "recovery_pending", "native_failure",
            "native-failure", expected_state="AUTHORIZED", expected_readiness="ready_to_author",
            expected_pending_action=None,
        )
        repository.transition(
            mission.mission_id, MissionState.ACTIVE, "authoring_verified", None, "technical-recovery",
            expected_state="NEEDS_DECISION", expected_readiness="recovery_pending",
            expected_pending_action=None,
        )
        assert conn.execute(
            "SELECT state FROM unattended_missions WHERE mission_id=?", (mission.mission_id,)
        ).fetchone() == ("AUTHORIZED",)

        authority = orchestrator_main._MissionExecutionAuthority.__new__(
            orchestrator_main._MissionExecutionAuthority
        )
        authority.conn, authority.mission_id, authority.job_id = conn, mission.mission_id, "successor"
        authority.candidate, authority.campaign = type("Candidate", (), {"id": 7})(), type("Campaign", (), {"id": 8})()
        monkeypatch.setattr(authority, "_assert_current_attribution", lambda: None)
        monkeypatch.setattr(orchestrator_main, "_now_utc_iso", lambda: "2099-01-01T00:00:00Z")

        authority.validate_before_prepare("MODEL4_REVALIDATION", "exact-current-claim")

        repository.transition(
            mission.mission_id, MissionState.NEEDS_DECISION, "recovery_pending", "later_failure",
            "later-failure", expected_state="ACTIVE", expected_readiness="authoring_verified",
            expected_pending_action=None,
        )
        assert conn.execute(
            "SELECT state FROM unattended_missions WHERE mission_id=?", (mission.mission_id,)
        ).fetchone() == ("AUTHORIZED",)
        with pytest.raises(ValueError, match="mission execution authority is not active"):
            authority.validate_before_prepare("MODEL4_REVALIDATION", "exact-current-claim")
    finally:
        conn.close()


def test_recovery_early_authority_allows_its_exact_claim_and_utc_equivalent_expiry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A claimed retry reaches tick preparation; only dispatch reserves Model4."""
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE unattended_missions(mission_id TEXT, digest TEXT, state TEXT, readiness TEXT, measured_outcome TEXT, authorization_json TEXT, expires_at_utc TEXT);
        CREATE TABLE unattended_mission_transitions(mission_id TEXT, ordinal INTEGER, from_state TEXT, to_state TEXT, readiness TEXT, measured_outcome TEXT, effect_id TEXT, recorded_at_utc TEXT);
        CREATE TABLE unattended_mission_effects(mission_id TEXT, kind TEXT, state TEXT, effect_id TEXT);
        CREATE TABLE professional_execution_claim_bindings(attempt_id TEXT, operator_job_id TEXT);
        CREATE TABLE professional_stage_attempts(attempt_id TEXT, candidate_id INTEGER, stage TEXT, retry_ordinal INTEGER, state TEXT, receipt_json TEXT, verdict TEXT);
        CREATE TABLE operator_job_oos_bindings(operator_job_id TEXT);
        CREATE TABLE oos_results(candidate_id INTEGER);
        CREATE TABLE unattended_mission_budget_reservations(mission_id TEXT, kind TEXT, logical_subject TEXT, intent_sha256 TEXT);
        CREATE TABLE operator_jobs(id TEXT, intent_sha256 TEXT);
        CREATE TABLE drive_recoveries(predecessor_job_id TEXT, successor_job_id TEXT);
        CREATE TABLE unattended_mission_technical_recovery_authorities(
            mission_id TEXT, campaign_id INTEGER, candidate_id INTEGER,
            successor_operator_job_id TEXT, predecessor_operator_job_id TEXT, expires_at_utc TEXT
        );
    """)
    conn.execute("INSERT INTO unattended_missions VALUES('mission','digest','AUTHORIZED','ready_to_author',NULL,'{}','2099-01-01T00:01:00+00:00')")
    conn.execute("INSERT INTO unattended_mission_transitions VALUES('mission',1,'AUTHORIZED','ACTIVE','authoring_verified',NULL,'technical-recovery','2099-01-01T00:00:00Z')")
    conn.execute("INSERT INTO operator_jobs VALUES('successor','intent')")
    conn.execute("INSERT INTO drive_recoveries VALUES('predecessor','successor')")
    conn.execute("INSERT INTO unattended_mission_budget_reservations VALUES('mission','DRIVE_ADMISSION','successor','intent')")
    conn.execute("INSERT INTO unattended_mission_budget_reservations VALUES('mission','TRANSIENT_RETRY','successor','intent')")
    conn.execute("INSERT INTO professional_stage_attempts VALUES('attempt',7,'winner-revalidation',2,'DISPATCHED',NULL,NULL)")
    conn.execute("INSERT INTO professional_execution_claim_bindings VALUES('attempt','successor')")
    authority = orchestrator_main._MissionExecutionAuthority.__new__(
        orchestrator_main._MissionExecutionAuthority
    )
    authority.conn, authority.mission_id, authority.job_id = conn, "mission", "successor"
    authority.candidate, authority.campaign = type("Candidate", (), {"id": 7})(), type("Campaign", (), {"id": 8})()
    monkeypatch.setattr(authority, "_assert_current_attribution", lambda: None)
    monkeypatch.setattr(
        authority, "_recovery_authority",
        lambda: ("predecessor", "2099-01-01T00:01:00+00:00", "a", "i", "d", "a", "i", "d"),
    )
    monkeypatch.setattr(orchestrator_main, "_now_utc_iso", lambda: "2099-01-01T00:00:00Z")

    authority.validate_before_prepare("MODEL4_REVALIDATION", "attempt")
    conn.execute("INSERT INTO professional_stage_attempts VALUES('prior',7,'winner-revalidation',1,'COMMITTED','receipt','PASS')")
    conn.execute("INSERT INTO professional_execution_claim_bindings VALUES('prior','successor')")
    with pytest.raises(ValueError, match="uncertain execution effects"):
        authority.validate_before_prepare("MODEL4_REVALIDATION", "attempt")


def test_recovery_early_authority_allows_passing_model4_before_exact_final_oos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Final OOS accepts its own claim and the committed revalidation prerequisite."""
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE unattended_missions(mission_id TEXT, digest TEXT, state TEXT, readiness TEXT, measured_outcome TEXT, authorization_json TEXT, expires_at_utc TEXT);
        CREATE TABLE unattended_mission_transitions(mission_id TEXT, ordinal INTEGER, from_state TEXT, to_state TEXT, readiness TEXT, measured_outcome TEXT, effect_id TEXT, recorded_at_utc TEXT);
        CREATE TABLE unattended_mission_effects(mission_id TEXT, kind TEXT, state TEXT, effect_id TEXT);
        CREATE TABLE professional_execution_claim_bindings(attempt_id TEXT, operator_job_id TEXT);
        CREATE TABLE professional_stage_attempts(attempt_id TEXT, candidate_id INTEGER, stage TEXT, retry_ordinal INTEGER, state TEXT, receipt_json TEXT, verdict TEXT);
        CREATE TABLE operator_job_oos_bindings(operator_job_id TEXT);
        CREATE TABLE oos_results(candidate_id INTEGER);
        CREATE TABLE unattended_mission_budget_reservations(mission_id TEXT, kind TEXT, logical_subject TEXT, intent_sha256 TEXT);
        CREATE TABLE operator_jobs(id TEXT, intent_sha256 TEXT);
        CREATE TABLE drive_recoveries(predecessor_job_id TEXT, successor_job_id TEXT);
        CREATE TABLE unattended_mission_technical_recovery_authorities(
            mission_id TEXT, campaign_id INTEGER, candidate_id INTEGER,
            successor_operator_job_id TEXT, predecessor_operator_job_id TEXT, expires_at_utc TEXT
        );
    """)
    conn.execute("INSERT INTO unattended_missions VALUES('mission','digest','AUTHORIZED','ready_to_author',NULL,'{}','2099-01-02T00:00:00+00:00')")
    conn.execute("INSERT INTO unattended_mission_transitions VALUES('mission',1,'AUTHORIZED','ACTIVE','authoring_verified',NULL,'technical-recovery','2099-01-01T00:00:00Z')")
    conn.execute("INSERT INTO operator_jobs VALUES('successor','intent')")
    conn.execute("INSERT INTO drive_recoveries VALUES('p','successor')")
    conn.execute("INSERT INTO unattended_mission_budget_reservations VALUES('mission','DRIVE_ADMISSION','successor','intent')")
    conn.execute("INSERT INTO unattended_mission_budget_reservations VALUES('mission','TRANSIENT_RETRY','successor','intent')")
    conn.execute("INSERT INTO professional_stage_attempts VALUES('model4',7,'winner-revalidation',2,'COMMITTED','receipt','PASS')")
    conn.execute("INSERT INTO professional_stage_attempts VALUES('final',7,'final-oos',1,'DISPATCHED',NULL,NULL)")
    conn.execute("INSERT INTO professional_execution_claim_bindings VALUES('model4','successor')")
    conn.execute("INSERT INTO professional_execution_claim_bindings VALUES('final','successor')")
    conn.execute("INSERT INTO unattended_mission_budget_reservations VALUES('mission','MODEL4_REVALIDATION','winner-revalidation;attempt=model4','digest')")
    authority = orchestrator_main._MissionExecutionAuthority.__new__(orchestrator_main._MissionExecutionAuthority)
    authority.conn, authority.mission_id, authority.job_id = conn, "mission", "successor"
    authority.candidate, authority.campaign = type("Candidate", (), {"id": 7})(), type("Campaign", (), {"id": 8})()
    monkeypatch.setattr(authority, "_assert_current_attribution", lambda: None)
    monkeypatch.setattr(authority, "_recovery_authority", lambda: ("p", "2099-01-02T00:00:00+00:00", "a", "i", "d", "a", "i", "d"))
    monkeypatch.setattr(orchestrator_main, "_now_utc_iso", lambda: "2099-01-01T00:00:00Z")

    authority.validate_before_prepare("FINAL_OOS", "final")
    conn.execute("INSERT INTO professional_stage_attempts VALUES('conflict',7,'final-oos',2,'DISPATCHED',NULL,NULL)")
    conn.execute("INSERT INTO professional_execution_claim_bindings VALUES('conflict','successor')")
    with pytest.raises(ValueError, match="mission technical recovery"):
        authority.validate_before_prepare("FINAL_OOS", "final")


def test_recovery_transient_credit_binds_one_exact_retry_subject(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A recovery retry is idempotent only for its immutable external subject."""
    from contextlib import nullcontext

    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE operator_jobs(id TEXT, intent_sha256 TEXT);
        CREATE TABLE unattended_mission_technical_recovery_authorities(
            mission_id TEXT, successor_operator_job_id TEXT
        );
        CREATE TABLE unattended_mission_budget_reservations(
            mission_id TEXT, reservation_id TEXT, kind TEXT, logical_subject TEXT, intent_sha256 TEXT
        );
        CREATE TABLE unattended_mission_technical_recovery_transient_uses(
            mission_id TEXT, successor_operator_job_id TEXT, reservation_id TEXT,
            retry_subject TEXT, intent_sha256 TEXT
        );
    """)
    conn.execute("INSERT INTO operator_jobs VALUES('successor','intent')")
    conn.execute("INSERT INTO unattended_mission_budget_reservations VALUES('mission','credit','TRANSIENT_RETRY','successor','intent')")
    authority = orchestrator_main._MissionExecutionAuthority.__new__(orchestrator_main._MissionExecutionAuthority)
    authority.conn, authority.mission_id, authority.job_id = conn, "mission", "successor"
    monkeypatch.setattr(authority, "_recovery_authority", lambda: ("p",))
    monkeypatch.setattr("rtb.storage.missions.mission_write_authority", lambda _conn: nullcontext())

    reservations_before = conn.execute(
        "SELECT COUNT(*) FROM unattended_mission_budget_reservations"
    ).fetchone()[0]
    authority("TRANSIENT_RETRY", "winner-revalidation-retry;attempt=exact")
    authority("TRANSIENT_RETRY", "winner-revalidation-retry;attempt=exact")
    with pytest.raises(ValueError, match="already consumed"):
        authority("TRANSIENT_RETRY", "winner-revalidation-retry;attempt=different")
    assert conn.execute(
        "SELECT retry_subject FROM unattended_mission_technical_recovery_transient_uses"
    ).fetchall() == [("winner-revalidation-retry;attempt=exact",)]
    assert conn.execute(
        "SELECT COUNT(*) FROM unattended_mission_budget_reservations"
    ).fetchone()[0] == reservations_before
