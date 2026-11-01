"""Tests for `rtb.orchestrator.bootstrap`.

PR1a (config loader half, design D5/D6): `load_pipeline_configs()` and
the closed `OOS_CRITERION_REGISTRY`.

PR1b (this addition): identity resolution (design D3/D4), artifacts/
usage composition, and outcome->JSON/exit-code mapping (design
D7/D8/D9) -- the module's remaining three halves. Both slices stay
INERT: nothing under `rtb/src/rtb` calls any of these functions yet.
"""

from __future__ import annotations

import copy
import dataclasses
import os
from pathlib import Path
from typing import Any

import pytest

import rtb.orchestrator.bootstrap as bootstrap_module
from rtb.campaign.errors import CampaignRuntimeOrderingError
from rtb.campaign.states import CandidateState
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.orchestrator.bootstrap import (
    OOS_CRITERION_REGISTRY,
    ConfigLoadError,
    LauncherOutcomeKind,
    build_result_document,
    compose_campaign_usage,
    compose_candidate_artifacts,
    load_pipeline_configs,
    outcome_to_document,
    resolve_strategy_identity,
    stage_candidate_artifacts,
)
from rtb.orchestrator.errors import (
    ArtifactMissingError,
    CandidateStagingError,
    IdentityMismatchError,
    MagicNumberAllocationExhaustedError,
)
from rtb.orchestrator.models import (
    MonteCarloConfig,
    OptimizationConfig,
    OutcomeKind,
    PipelineConfigs,
    PipelineOutcome,
    SensitivityConfig,
    SmokeConfig,
    TerminalRetryDisposition,
    WalkForwardConfig,
    default_oos_criterion,
)
from rtb.registry.models import Mode, TerminalConfig
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.errors import DuplicateMagicNumberError
from rtb.storage.repositories import Strategy, StrategyRepository
from rtb.tester.guard import ApprovedTarget
from rtb.walkforward.errors import WalkForwardError


def _research_terminal_under(tmp_path: Path, *, terminal_id: str = "research_01") -> ApprovedTarget:
    """Mirrors `test_flow_adapters.py::_research_terminal_under()`: builds
    an `ApprovedTarget` rooted at `tmp_path`, never a fixed real
    filesystem path, so every test below stays fully contained under
    pytest's own tmp directory -- no real terminal, MetaEditor, or
    research-mode process is ever touched."""
    terminal_root = tmp_path / "Research-01"
    exe_path = terminal_root / "terminal64.exe"
    terminal = TerminalConfig(
        id=terminal_id, path=str(exe_path), mode=Mode.RESEARCH, installed=True
    )
    return ApprovedTarget(terminal, research_prefix=str(tmp_path))


_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}


@pytest.fixture
def conn():
    return db.connect(":memory:")


def _make_campaign(conn, *, campaign_id: str = "camp_001"):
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


def _make_candidate(conn, campaign_row_id: int, *, candidate_id: str = "cand_001"):
    return CandidateRepository(conn).create(
        campaign_id=campaign_row_id,
        candidate_id=candidate_id,
        state="IDEA",
        params_json="{}",
        generation=2,
        parameter_count=5,
        complexity_score=1.5,
        created_at_utc="2020-01-01T00:00:00Z",
    )

_VALID_CONFIG: dict[str, Any] = {
    "walk_forward": {},
    "sensitivity": {"perturbations": [{"name": "period", "step": 1.0}]},
    "monte_carlo": {},
    "optimization": {
        "axes": [{"name": "period", "step": 1.0}],
        "promotion_shortlist_k": 2,
    },
    "smoke": {"window_days": 5},
}


def _valid_config() -> dict[str, Any]:
    """A fresh deep copy per test -- callers mutate freely without
    leaking state across tests."""
    return copy.deepcopy(_VALID_CONFIG)


class TestLoadPipelineConfigsHappyPath:
    def test_minimal_valid_config_builds_every_section(self) -> None:
        result = load_pipeline_configs(_valid_config())

        assert isinstance(result, PipelineConfigs)
        assert isinstance(result.walk_forward, WalkForwardConfig)
        assert isinstance(result.sensitivity, SensitivityConfig)
        assert isinstance(result.monte_carlo, MonteCarloConfig)
        assert isinstance(result.optimization, OptimizationConfig)
        assert isinstance(result.smoke, SmokeConfig)
        assert result.smoke.window_days == 5
        assert result.sensitivity.perturbations[0].name == "period"
        assert result.optimization.axes[0].name == "period"

    def test_direct_constructor_refuses_fidelity_shortlist_conflict(self) -> None:
        result = load_pipeline_configs(_valid_config())
        mismatched_optimization = dataclasses.replace(
            result.optimization, promotion_shortlist_k=3
        )
        with pytest.raises(ValueError, match="promotion_shortlist_k"):
            dataclasses.replace(
                result,
                optimization=mismatched_optimization,
                execution_fidelity=ExecutionFidelityPolicy(),
            )

    def test_list_fields_become_tuples(self) -> None:
        data = _valid_config()
        data["monte_carlo"]["methods"] = ["cost", "dropout"]

        result = load_pipeline_configs(data)

        assert result.monte_carlo.methods == ("cost", "dropout")
        assert isinstance(result.sensitivity.perturbations, tuple)
        assert isinstance(result.optimization.axes, tuple)


class TestLoadPipelineConfigsMissingRequiredSection:
    def test_missing_required_section_raises_config_load_error(self) -> None:
        data = _valid_config()
        del data["smoke"]

        with pytest.raises(ConfigLoadError, match="smoke"):
            load_pipeline_configs(data)


class TestLoadPipelineConfigsUnknownTopLevelKey:
    def test_unknown_top_level_key_raises_config_load_error(self) -> None:
        data = _valid_config()
        data["bogus_top_level_key"] = {}

        with pytest.raises(ConfigLoadError, match="bogus_top_level_key"):
            load_pipeline_configs(data)

    def test_config_not_a_json_object_raises_config_load_error(self) -> None:
        with pytest.raises(ConfigLoadError):
            load_pipeline_configs([])  # type: ignore[arg-type]


class TestLoadPipelineConfigsUnknownNestedKey:
    def test_unknown_key_inside_a_section_raises_config_load_error(self) -> None:
        data = _valid_config()
        data["walk_forward"]["bogus_field"] = 1

        with pytest.raises(ConfigLoadError, match="bogus_field"):
            load_pipeline_configs(data)

    def test_unknown_key_inside_a_nested_perturbation_item_raises_config_load_error(
        self,
    ) -> None:
        data = _valid_config()
        data["sensitivity"]["perturbations"][0]["bogus_item_key"] = 1

        with pytest.raises(ConfigLoadError, match="bogus_item_key"):
            load_pipeline_configs(data)

    def test_unknown_key_inside_a_nested_axis_item_raises_config_load_error(self) -> None:
        data = _valid_config()
        data["optimization"]["axes"][0]["bogus_axis_key"] = 1

        with pytest.raises(ConfigLoadError, match="bogus_axis_key"):
            load_pipeline_configs(data)


class TestLoadPipelineConfigsBadValueRejectedByPostInit:
    def test_bad_value_propagates_the_engines_own_typed_error_unchanged(self) -> None:
        data = _valid_config()
        data["walk_forward"]["n_folds"] = 0

        with pytest.raises(WalkForwardError):
            load_pipeline_configs(data)


class TestLoadPipelineConfigsInSampleCheckpoint:
    """The older bootstrap loader is the profile-preparation route.

    It must ACCEPT the optional `stop_after_in_sample` key, strictly validate
    it and FORWARD it to the same `PipelineConfigs` the driver reads. RED
    (SC2, before the change): the key was an unknown top-level key, so a
    profile declaring the checkpoint could not be prepared through this
    loader at all -- Doctor/profile preparation would report a malformed
    config for a field the canonical loader accepts.
    """

    def test_in_sample_checkpoint_omitted_and_explicit_false_keep_the_pipeline(
        self,
    ) -> None:
        assert load_pipeline_configs(_valid_config()).stop_after_in_sample is False

        data = _valid_config()
        data["stop_after_in_sample"] = False

        assert load_pipeline_configs(data).stop_after_in_sample is False

    def test_in_sample_checkpoint_true_is_forwarded_to_the_driver_config(self) -> None:
        data = _valid_config()
        data["stop_after_in_sample"] = True

        assert load_pipeline_configs(data).stop_after_in_sample is True

    @pytest.mark.parametrize("value", [None, 0, 1, "true", 1.0, [], {}])
    def test_in_sample_checkpoint_non_boolean_is_a_config_load_error(
        self, value: object
    ) -> None:
        data = _valid_config()
        data["stop_after_in_sample"] = value

        with pytest.raises(ConfigLoadError, match="stop_after_in_sample must be a bool"):
            load_pipeline_configs(data)


class TestOosCriterionResolution:
    def test_default_oos_criterion_resolves_when_key_is_absent(self) -> None:
        result = load_pipeline_configs(_valid_config())

        assert result.oos_criterion is default_oos_criterion
        assert result.oos_promotion_policy is None

    def test_professional_oos_promotion_policy_is_fixed_and_opt_in(self) -> None:
        data = _valid_config()
        data["oos_promotion_policy"] = "professional"

        result = load_pipeline_configs(data)

        assert result.oos_promotion_policy is not None
        assert result.oos_promotion_policy.canonical_json() == (
            '{"maximum_drawdown_pct":20.0,"maximum_is_degradation":0.5,'
            '"maximum_profit_concentration":0.5,"minimum_normal_approximation_count":5,"minimum_profitable_subperiod_fraction":0.6,'
            '"minimum_stressed_net_expectancy":0.0,"version":4}'
        )

    def test_explicit_default_name_resolves_the_same_callable(self) -> None:
        data = _valid_config()
        data["oos_criterion"] = "default"

        result = load_pipeline_configs(data)

        assert result.oos_criterion is default_oos_criterion

    def test_unknown_oos_criterion_name_raises_config_load_error(self) -> None:
        data = _valid_config()
        data["oos_criterion"] = "does_not_exist"

        with pytest.raises(ConfigLoadError, match="does_not_exist"):
            load_pipeline_configs(data)

    def test_non_string_oos_criterion_raises_config_load_error(self) -> None:
        data = _valid_config()
        data["oos_criterion"] = 123

        with pytest.raises(ConfigLoadError):
            load_pipeline_configs(data)


class TestOosCriterionRegistryIsClosed:
    def test_registry_contains_exactly_the_default_entry(self) -> None:
        assert dict(OOS_CRITERION_REGISTRY) == {"default": default_oos_criterion}


# -- PR1b: identity resolution (design D3/D4) --------------------------


class TestResolveStrategyIdentityFirstDrive:
    def test_first_drive_with_no_override_derives_and_registers(self, conn) -> None:
        result = resolve_strategy_identity(
            conn,
            strategy_id="s1",
            version=1,
            symbol="EURUSD",
            period="H1",
            now_fn=lambda: "2026-01-01T00:00:00Z",
        )

        assert result.magic_number == 1
        assert StrategyRepository(conn).get("s1", 1) == result


class TestResolveStrategyIdentityResume:
    def test_resume_reuses_persisted_row_without_reregistering(self, conn, monkeypatch) -> None:
        created = StrategyRepository(conn).register(
            strategy_id="s1",
            version=1,
            magic_number=100042,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )

        def _fail_if_called(self, **kwargs: object) -> None:
            raise AssertionError(f"register() must not be called on resume, got {kwargs!r}")

        monkeypatch.setattr(StrategyRepository, "register", _fail_if_called)

        result = resolve_strategy_identity(
            conn,
            strategy_id="s1",
            version=1,
            symbol="EURUSD",
            period="H1",
            now_fn=lambda: "2026-01-02T00:00:00Z",
        )

        assert result == created


class TestResolveStrategyIdentityMismatch:
    def test_found_row_symbol_mismatch_refuses(self, conn) -> None:
        StrategyRepository(conn).register(
            strategy_id="s1",
            version=1,
            magic_number=1,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )

        with pytest.raises(IdentityMismatchError, match="symbol"):
            resolve_strategy_identity(
                conn,
                strategy_id="s1",
                version=1,
                symbol="GBPUSD",
                period="H1",
                now_fn=lambda: "2026-01-02T00:00:00Z",
            )

    def test_found_row_operator_magic_number_mismatch_refuses(self, conn) -> None:
        StrategyRepository(conn).register(
            strategy_id="s1",
            version=1,
            magic_number=1,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )

        with pytest.raises(IdentityMismatchError, match="magic_number"):
            resolve_strategy_identity(
                conn,
                strategy_id="s1",
                version=1,
                symbol="EURUSD",
                period="H1",
                now_fn=lambda: "2026-01-02T00:00:00Z",
                magic_number=999,
            )


class TestResolveStrategyIdentityAllocationLoop:
    def test_operator_supplied_collision_refuses_without_retry(self, conn, monkeypatch) -> None:
        StrategyRepository(conn).register(
            strategy_id="other",
            version=1,
            magic_number=100042,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )
        calls = {"n": 0}
        real_register = StrategyRepository.register

        def _counting_register(self, **kwargs: object):
            calls["n"] += 1
            return real_register(self, **kwargs)

        monkeypatch.setattr(StrategyRepository, "register", _counting_register)

        with pytest.raises(DuplicateMagicNumberError):
            resolve_strategy_identity(
                conn,
                strategy_id="s1",
                version=1,
                symbol="EURUSD",
                period="H1",
                now_fn=lambda: "2026-01-02T00:00:00Z",
                magic_number=100042,
            )

        assert calls["n"] == 1

    def test_derived_collision_retries_bounded_then_raises(self, conn, monkeypatch) -> None:
        # `max_magic_number()` is pinned to a STALE value (500) while a
        # blocker row already occupies the derived candidate (501) --
        # simulating a concurrent-writer race a single-threaded test
        # cannot otherwise reproduce against a real connection. Every
        # attempt therefore derives the SAME colliding value.
        StrategyRepository(conn).register(
            strategy_id="blocker",
            version=1,
            magic_number=501,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )
        monkeypatch.setattr(StrategyRepository, "max_magic_number", lambda self: 500)

        # Count REAL register() attempts. Matching only on the message's
        # "3 attempt" text would pass even if the loop ran once, because
        # that number is interpolated from the `max_attempts` PARAMETER
        # rather than from the iterations actually performed -- the test
        # would then assert the bound was DOCUMENTED, not that it was
        # OBSERVED. Spying on the call count is what makes the bound
        # load-bearing.
        real_register = StrategyRepository.register
        attempts = {"n": 0}

        def _counting_register(self, **kwargs: object):
            attempts["n"] += 1
            return real_register(self, **kwargs)

        monkeypatch.setattr(StrategyRepository, "register", _counting_register)

        with pytest.raises(MagicNumberAllocationExhaustedError, match="3 attempt"):
            resolve_strategy_identity(
                conn,
                strategy_id="s1",
                version=1,
                symbol="EURUSD",
                period="H1",
                now_fn=lambda: "2026-01-02T00:00:00Z",
                max_attempts=3,
            )

        assert attempts["n"] == 3

    def test_concurrent_resume_via_duplicate_strategy_version_error(
        self, conn, monkeypatch
    ) -> None:
        real_get = StrategyRepository.get
        calls = {"n": 0}

        def _flaky_get(self, strategy_id: str, version: int):
            calls["n"] += 1
            if calls["n"] == 1:
                raise KeyError((strategy_id, version))
            return real_get(self, strategy_id, version)

        monkeypatch.setattr(StrategyRepository, "get", _flaky_get)

        # The "concurrent writer" already committed this identity before
        # our own register() attempt runs.
        StrategyRepository(conn).register(
            strategy_id="s1",
            version=1,
            magic_number=100042,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2026-01-01T00:00:00Z",
        )

        result = resolve_strategy_identity(
            conn,
            strategy_id="s1",
            version=1,
            symbol="EURUSD",
            period="H1",
            now_fn=lambda: "2026-01-02T00:00:00Z",
        )

        assert result.magic_number == 100042
        assert calls["n"] == 2


# -- PR1b: artifacts composition ---------------------------------------


class TestComposeCandidateArtifacts:
    def test_generated_entry_raises_when_mq5_missing(self, tmp_path) -> None:
        with pytest.raises(ArtifactMissingError, match=r"\.mq5"):
            compose_candidate_artifacts(
                workspace_root=tmp_path,
                design_id="d1",
                strategy_id="s1",
                code_sha256="abc123",
                entry_state=CandidateState.GENERATED,
                symbol="EURUSD",
                period="H1",
            )

    def test_generated_entry_succeeds_when_mq5_present(self, tmp_path) -> None:
        experts = tmp_path / "d1" / "Experts"
        experts.mkdir(parents=True)
        (experts / "s1.mq5").write_text("// source")

        result = compose_candidate_artifacts(
            workspace_root=tmp_path,
            design_id="d1",
            strategy_id="s1",
            code_sha256="abc123",
            entry_state=CandidateState.GENERATED,
            symbol="EURUSD",
            period="H1",
        )

        assert result.mq5_path == experts / "s1.mq5"
        assert result.ex5_path == experts / "s1.ex5"
        assert result.code_sha256 == "abc123"

    def test_later_entry_raises_when_ex5_missing(self, tmp_path) -> None:
        with pytest.raises(ArtifactMissingError, match=r"\.ex5"):
            compose_candidate_artifacts(
                workspace_root=tmp_path,
                design_id="d1",
                strategy_id="s1",
                code_sha256="abc123",
                entry_state=CandidateState.COMPILED,
                symbol="EURUSD",
                period="H1",
            )

    def test_later_entry_succeeds_with_only_ex5_present(self, tmp_path) -> None:
        experts = tmp_path / "d1" / "Experts"
        experts.mkdir(parents=True)
        (experts / "s1.ex5").write_bytes(b"\x00")

        result = compose_candidate_artifacts(
            workspace_root=tmp_path,
            design_id="d1",
            strategy_id="s1",
            code_sha256="abc123",
            entry_state=CandidateState.COMPILED,
            symbol="EURUSD",
            period="H1",
        )

        assert result.ex5_path == experts / "s1.ex5"
        # `mq5_path` stays deterministically populated even though the
        # file itself is absent past `GENERATED` -- see the module's own
        # docstring: it is simply unused, never checked, past that entry.
        assert result.mq5_path == experts / "s1.mq5"


# -- Candidate-artifact staging into the terminal tree (change
# `orchestrator-candidate-staging`) -------------------------------------


def _write_mq5(workspace_root: Path, *, design_id: str, strategy_id: str) -> Path:
    experts_dir = workspace_root / design_id / "Experts"
    experts_dir.mkdir(parents=True, exist_ok=True)
    mq5_path = experts_dir / f"{strategy_id}.mq5"
    mq5_path.write_text("// fake source", encoding="utf-8")
    return mq5_path


class TestStageCandidateArtifacts:
    def test_staged_layout_satisfies_the_driver_guard(self, tmp_path: Path) -> None:
        """The staged `.mq5`/`.ex5` pair must resolve under BOTH
        `approved.path`'s own directory tree (`driver._step_generated()`'s
        research-tree confinement guard) AND that tree's own `MQL5/
        Experts` subdirectory (`run_backtest()`'s own `_relativize_
        expert()` requirement) -- at the ONE fixed location `<terminal_
        dir>/MQL5/Experts/rtb-generation/<design_id>/`."""
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        workspace_root = tmp_path / "generation"
        _write_mq5(workspace_root, design_id="d1", strategy_id="s1")
        artifacts = compose_candidate_artifacts(
            workspace_root=workspace_root,
            design_id="d1",
            strategy_id="s1",
            code_sha256="abc123",
            entry_state=CandidateState.GENERATED,
            symbol="EURUSD",
            period="H1",
        )

        with stage_candidate_artifacts(approved=approved, artifacts=artifacts) as staged:
            expected_project_dir = terminal_dir / "MQL5" / "Experts" / "rtb-generation" / "d1"
            assert staged.mq5_path == expected_project_dir / "Experts" / "s1.mq5"
            assert staged.ex5_path == expected_project_dir / "Experts" / "s1.ex5"
            assert staged.mq5_path.is_file()
            assert staged.mq5_path.read_text(encoding="utf-8") == "// fake source"
            # The driver's own guard: both artifact paths resolve under
            # `approved.path`'s own directory tree.
            resolved_terminal_dir = Path(os.path.realpath(str(terminal_dir)))
            assert Path(os.path.realpath(str(staged.mq5_path))).is_relative_to(
                resolved_terminal_dir
            )
            # `run_backtest()`'s own relativization requirement: hangs
            # under `MQL5/Experts`.
            assert staged.ex5_path.is_relative_to(terminal_dir / "MQL5" / "Experts")
            # The original workspace artifact is untouched -- staging is a
            # COPY, never a move; `rtb.flow` minting keeps the workspace
            # as the code's home.
            assert (workspace_root / "d1" / "Experts" / "s1.mq5").is_file()

        # Cleaned up on the way out (success path).
        assert not expected_project_dir.exists()

    def test_cleaned_up_on_success_and_on_failure(self, tmp_path: Path) -> None:
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        workspace_root = tmp_path / "generation"
        _write_mq5(workspace_root, design_id="d2", strategy_id="s2")
        artifacts = compose_candidate_artifacts(
            workspace_root=workspace_root,
            design_id="d2",
            strategy_id="s2",
            code_sha256="abc123",
            entry_state=CandidateState.GENERATED,
            symbol="EURUSD",
            period="H1",
        )
        staged_root = terminal_dir / "MQL5" / "Experts" / "rtb-generation" / "d2"

        # Success path.
        with stage_candidate_artifacts(approved=approved, artifacts=artifacts) as staged:
            assert staged.mq5_path.is_file()
        assert not staged_root.exists()

        # Failure path -- the exception propagates, but the staged copy
        # is still removed (mirrors `make_real_compile_fn()`'s own
        # `try`/`finally` discipline: cleanup happens success OR failure).
        class _Boom(Exception):
            pass

        with pytest.raises(_Boom):
            with stage_candidate_artifacts(approved=approved, artifacts=artifacts) as staged:
                assert staged.mq5_path.is_file()
                raise _Boom("simulated failure mid-pipeline")
        assert not staged_root.exists()

    def test_refuses_before_any_copy_when_staging_root_resolves_outside_tree(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Fail-closed defense in depth (mirrors `rtb.flow.adapters.
        make_real_compile_fn()`'s own independent re-check): a
        `monkeypatch`d `os.path.realpath` simulates a junction/symlink
        redirecting the derived staging root OUTSIDE the approved
        terminal's own tree -- proven the SAME way `test_orchestrator_
        driver_front.py::test_confinement_check_is_realpath_symmetric_
        across_a_junction` proves the driver's own analogous check."""
        approved = _research_terminal_under(tmp_path)
        workspace_root = tmp_path / "generation"
        _write_mq5(workspace_root, design_id="d3", strategy_id="s3")
        artifacts = compose_candidate_artifacts(
            workspace_root=workspace_root,
            design_id="d3",
            strategy_id="s3",
            code_sha256="abc123",
            entry_state=CandidateState.GENERATED,
            symbol="EURUSD",
            period="H1",
        )
        outside_tree = tmp_path / "outside-the-terminal-tree"
        real_realpath = os.path.realpath
        staging_suffix = os.path.normpath("MQL5/Experts/rtb-generation")

        def _fake_realpath(path: object, *args: object, **kwargs: object) -> str:
            normalized = os.path.normpath(str(path))
            if normalized.endswith(staging_suffix):
                return str(outside_tree)
            return real_realpath(normalized)

        monkeypatch.setattr(bootstrap_module.os.path, "realpath", _fake_realpath)

        with pytest.raises(CandidateStagingError, match="does not resolve under"):
            with stage_candidate_artifacts(approved=approved, artifacts=artifacts):
                pass

        # Nothing was ever copied -- the refusal happened before any
        # filesystem mutation.
        assert not outside_tree.exists()

    def test_already_in_tree_workspace_is_not_double_staged(self, tmp_path: Path) -> None:
        """An operator pointing `--workspace-root` directly under the
        terminal's own `rtb-generation` staging subtree (e.g. a
        resumed/already-staged candidate) must not be copied into itself
        -- that would either collapse onto the owned root or nest a
        duplicate copy inside itself. `stage_candidate_artifacts()` must
        detect the workspace is ALREADY in-tree and use it as-is, with no
        copy and no cleanup."""
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        already_in_tree_workspace = terminal_dir / "MQL5" / "Experts" / "rtb-generation"
        _write_mq5(already_in_tree_workspace, design_id="d4", strategy_id="s4")
        artifacts = compose_candidate_artifacts(
            workspace_root=already_in_tree_workspace,
            design_id="d4",
            strategy_id="s4",
            code_sha256="abc123",
            entry_state=CandidateState.GENERATED,
            symbol="EURUSD",
            period="H1",
        )
        original_mq5_path = artifacts.mq5_path

        with stage_candidate_artifacts(approved=approved, artifacts=artifacts) as staged:
            # Used as-is -- no nested duplicate created underneath it.
            assert staged.mq5_path == original_mq5_path
            assert staged.ex5_path == artifacts.ex5_path

        # Never removed -- this function did not create it, so it does
        # not own cleaning it up either.
        assert original_mq5_path.is_file()

    def test_compiled_ex5_is_copied_back_to_the_workspace_on_success(
        self, tmp_path: Path
    ) -> None:
        """Bounded fix (change `orchestrator-candidate-staging`, FIX 1):
        mirrors `rtb.flow.adapters.make_real_compile_fn()`'s own
        copy-back -- the element the original staging mirror dropped,
        which left any candidate persisting an entry state past
        `GENERATED` permanently unresumable (`compose_candidate_
        artifacts()`'s `required_path = ex5_path` branch would find
        nothing)."""
        approved = _research_terminal_under(tmp_path)
        workspace_root = tmp_path / "generation"
        _write_mq5(workspace_root, design_id="d5", strategy_id="s5")
        artifacts = compose_candidate_artifacts(
            workspace_root=workspace_root,
            design_id="d5",
            strategy_id="s5",
            code_sha256="abc123",
            entry_state=CandidateState.GENERATED,
            symbol="EURUSD",
            period="H1",
        )
        workspace_ex5_path = workspace_root / "d5" / "Experts" / "s5.ex5"

        with stage_candidate_artifacts(approved=approved, artifacts=artifacts) as staged:
            # Simulates the driver's own compile step writing the `.ex5`
            # next to the staged `.mq5`.
            staged.ex5_path.write_bytes(b"fake compiled bytecode")
            assert not workspace_ex5_path.exists()

        assert workspace_ex5_path.is_file()
        assert workspace_ex5_path.read_bytes() == b"fake compiled bytecode"

    def test_compiled_ex5_is_copied_back_to_the_workspace_on_failure(
        self, tmp_path: Path
    ) -> None:
        """The resume case FIX 1 exists for: a drive that reaches
        `COMPILED` and then fails on a LATER step (a failing backtest,
        say) must still leave a workspace `.ex5` behind so a later
        invocation can resume past `GENERATED`."""
        approved = _research_terminal_under(tmp_path)
        workspace_root = tmp_path / "generation"
        _write_mq5(workspace_root, design_id="d6", strategy_id="s6")
        artifacts = compose_candidate_artifacts(
            workspace_root=workspace_root,
            design_id="d6",
            strategy_id="s6",
            code_sha256="abc123",
            entry_state=CandidateState.GENERATED,
            symbol="EURUSD",
            period="H1",
        )
        workspace_ex5_path = workspace_root / "d6" / "Experts" / "s6.ex5"

        class _Boom(Exception):
            pass

        with pytest.raises(_Boom):
            with stage_candidate_artifacts(approved=approved, artifacts=artifacts) as staged:
                staged.ex5_path.write_bytes(b"fake compiled bytecode")
                raise _Boom("simulated failure after COMPILED")

        assert workspace_ex5_path.is_file()
        assert workspace_ex5_path.read_bytes() == b"fake compiled bytecode"

    def test_absent_staged_ex5_is_not_an_error(self, tmp_path: Path) -> None:
        """A drive that refuses (or fails) before ever compiling never
        produces a staged `.ex5` -- normal, not an error: no copy, no
        complaint, and the staged tree is still removed."""
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        workspace_root = tmp_path / "generation"
        _write_mq5(workspace_root, design_id="d7", strategy_id="s7")
        artifacts = compose_candidate_artifacts(
            workspace_root=workspace_root,
            design_id="d7",
            strategy_id="s7",
            code_sha256="abc123",
            entry_state=CandidateState.GENERATED,
            symbol="EURUSD",
            period="H1",
        )
        workspace_ex5_path = workspace_root / "d7" / "Experts" / "s7.ex5"
        staged_root = terminal_dir / "MQL5" / "Experts" / "rtb-generation" / "d7"

        with stage_candidate_artifacts(approved=approved, artifacts=artifacts) as staged:
            assert not staged.ex5_path.exists()  # never compiled in this drive

        assert not workspace_ex5_path.exists()
        assert not staged_root.exists()

    def test_staged_tree_is_still_removed_when_copy_back_fails(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A copy-back failure (e.g. a locked destination file) must
        never leave the staged tree behind inside the real terminal
        installation -- the removal still runs, and the failure is
        logged at ERROR (naming both paths) rather than raised, so it
        cannot mask the pipeline outcome this drive already computed."""
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        workspace_root = tmp_path / "generation"
        _write_mq5(workspace_root, design_id="d8", strategy_id="s8")
        artifacts = compose_candidate_artifacts(
            workspace_root=workspace_root,
            design_id="d8",
            strategy_id="s8",
            code_sha256="abc123",
            entry_state=CandidateState.GENERATED,
            symbol="EURUSD",
            period="H1",
        )
        staged_root = terminal_dir / "MQL5" / "Experts" / "rtb-generation" / "d8"

        real_copyfile = bootstrap_module.shutil.copyfile

        def _fake_copyfile(src: object, dst: object) -> None:
            if str(dst).endswith("s8.ex5"):
                raise OSError("simulated: destination locked")
            real_copyfile(src, dst)

        monkeypatch.setattr(bootstrap_module.shutil, "copyfile", _fake_copyfile)

        with caplog.at_level("ERROR", logger="rtb.orchestrator.bootstrap"):
            with stage_candidate_artifacts(approved=approved, artifacts=artifacts) as staged:
                staged.ex5_path.write_bytes(b"fake compiled bytecode")

        assert not staged_root.exists()
        assert "failed to copy compiled artifact back" in caplog.text


# -- PR1b: campaign usage composition -----------------------------------


class TestComposeCampaignUsage:
    def test_usage_composition_against_a_fixed_clock(self, conn) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate(conn, campaign.id)

        usage = compose_campaign_usage(
            conn,
            campaign=campaign,
            candidate=candidate,
            now_fn=lambda: "2020-01-01T01:00:00Z",
        )

        assert usage.candidate_count == 1
        assert usage.generation == candidate.generation
        assert usage.optimization_passes == candidate.optimization_passes
        assert usage.parameter_count == candidate.parameter_count
        assert usage.complexity_score == candidate.complexity_score
        assert usage.elapsed_runtime_seconds == 3600.0

    def test_negative_elapsed_raises_campaign_runtime_ordering_error(self, conn) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate(conn, campaign.id)

        with pytest.raises(CampaignRuntimeOrderingError):
            compose_campaign_usage(
                conn,
                campaign=campaign,
                candidate=candidate,
                now_fn=lambda: "2019-01-01T00:00:00Z",
            )


# -- PR1b: outcome -> JSON / exit-code mapping (design D7/D8/D9) --------


class TestOutcomeToDocument:
    def test_approved_maps_to_exit_0_with_no_retry_hint(self) -> None:
        outcome = PipelineOutcome(kind=OutcomeKind.APPROVED, final_state="APPROVED_FOR_DEMO")

        doc, exit_code = outcome_to_document(
            outcome, candidate_id="c1", campaign_id="camp1", strategy=None, max_attempts=2
        )

        assert exit_code == 0
        assert doc["kind"] == "APPROVED"
        assert "retry_hint" not in doc

    def test_rejected_by_gate_maps_to_exit_3_never_1(self) -> None:
        outcome = PipelineOutcome(
            kind=OutcomeKind.REJECTED_BY_GATE, final_state="CANDIDATE_REJECTED"
        )

        doc, exit_code = outcome_to_document(
            outcome, candidate_id="c1", campaign_id="camp1", strategy=None, max_attempts=2
        )

        assert exit_code == 3
        assert doc["kind"] == "REJECTED_BY_GATE"

    def test_inconclusive_below_ceiling_gets_retry_will_not_help(self) -> None:
        outcome = PipelineOutcome(
            kind=OutcomeKind.INCONCLUSIVE, final_state="OPTIMIZED", failure="boom", attempts=1
        )

        doc, exit_code = outcome_to_document(
            outcome, candidate_id="c1", campaign_id="camp1", strategy=None, max_attempts=2
        )

        assert exit_code == 4
        assert doc["retry_hint"] == "retry-will-not-help"

    def test_inconclusive_at_ceiling_gets_retry_may_help(self) -> None:
        outcome = PipelineOutcome(
            kind=OutcomeKind.INCONCLUSIVE, final_state="OPTIMIZED", failure="boom", attempts=2
        )

        doc, _exit_code = outcome_to_document(
            outcome, candidate_id="c1", campaign_id="camp1", strategy=None, max_attempts=2
        )

        assert doc["retry_hint"] == "retry-may-help"

    def test_legacy_positional_oos_retry_hint_serializes_unchanged(self) -> None:
        outcome = PipelineOutcome(
            OutcomeKind.OPERATOR_DECISION_REQUIRED,
            "OPTIMIZED",
            None,
            "OPTIMIZED",
            None,
            1,
            None,
            "confirm-oos-spend",
        )

        doc, _exit_code = outcome_to_document(
            outcome, candidate_id="c1", campaign_id="camp1", strategy=None, max_attempts=2
        )

        assert doc["retry_hint"] == "confirm-oos-spend"

    def test_nonretryable_terminal_fact_overrides_attempt_ceiling(self) -> None:
        """The terminal classification, rather than attempt count, controls the hint."""
        outcome = PipelineOutcome(
            kind=OutcomeKind.INCONCLUSIVE,
            final_state="BACKTESTED",
            failure="InsufficientTradesError: fewer than 5 trades in the Monte Carlo resample",
            attempts=3,
            terminal_retry_disposition=TerminalRetryDisposition.NONRETRYABLE,
        )

        doc, _exit_code = outcome_to_document(
            outcome, candidate_id="c1", campaign_id="camp1", strategy=None, max_attempts=3
        )

        assert doc["retry_hint"] == "retry-will-not-help"
        assert doc["failure"] == outcome.failure

    def test_operator_decision_required_serializes_incident_as_a_clean_pause(self) -> None:
        outcome = PipelineOutcome(
            kind=OutcomeKind.OPERATOR_DECISION_REQUIRED,
            final_state="OPTIMIZED",
            stopped_at="OPTIMIZED",
            divergence_incident_id=17,
        )

        doc, exit_code = outcome_to_document(
            outcome, candidate_id="c1", campaign_id="camp1", strategy=None, max_attempts=2
        )

        assert (doc["kind"], doc["divergence_incident_id"], exit_code) == (
            "OPERATOR_DECISION_REQUIRED", 17, 0,
        )

    def test_rejected_by_operator_serializes_its_incident_as_a_normal_refusal(self) -> None:
        outcome = PipelineOutcome(
            kind=OutcomeKind.REJECTED_BY_OPERATOR,
            final_state="CANDIDATE_REJECTED",
            divergence_incident_id=17,
        )

        doc, exit_code = outcome_to_document(
            outcome, candidate_id="c1", campaign_id="camp1", strategy=None, max_attempts=2
        )

        assert (doc["kind"], doc["divergence_incident_id"], exit_code) == (
            "REJECTED_BY_OPERATOR", 17, 3,
        )

    def test_strategy_is_narrowed_to_exactly_three_fields(self) -> None:
        strategy = Strategy(
            id=1,
            strategy_id="s1",
            version=1,
            magic_number=42,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        outcome = PipelineOutcome(kind=OutcomeKind.APPROVED, final_state="APPROVED_FOR_DEMO")

        doc, _exit_code = outcome_to_document(
            outcome, candidate_id="c1", campaign_id="camp1", strategy=strategy, max_attempts=2
        )

        assert doc["strategy"] == {"strategy_id": "s1", "version": 1, "magic_number": 42}


class TestBuildResultDocumentRefusedAndFailed:
    def test_refused_maps_to_exit_5_with_no_retry_hint(self) -> None:
        doc, exit_code = build_result_document(
            LauncherOutcomeKind.REFUSED,
            candidate_id=None,
            campaign_id=None,
            failure="unknown --terminal-id",
        )

        assert exit_code == 5
        assert doc["kind"] == "REFUSED"
        assert doc["failure"] == "unknown --terminal-id"
        assert "retry_hint" not in doc

    def test_failed_maps_to_exit_1(self) -> None:
        doc, exit_code = build_result_document(
            LauncherOutcomeKind.FAILED,
            candidate_id="c1",
            campaign_id="camp1",
            failure="sqlite3.IntegrityError: constraint violated",
        )

        assert exit_code == 1
        assert doc["kind"] == "FAILED"

    def test_every_reachable_outcome_document_carries_exactly_one_of_each_exit_code(
        self,
    ) -> None:
        seen_codes = {
            kind: build_result_document(kind, candidate_id=None, campaign_id=None)[1]
            for kind in LauncherOutcomeKind
        }

        assert seen_codes == {
            LauncherOutcomeKind.APPROVED: 0,
            LauncherOutcomeKind.FAILED: 1,
            LauncherOutcomeKind.REJECTED_BY_GATE: 3,
            LauncherOutcomeKind.POSITIVE_INCONCLUSIVE: 3,
            LauncherOutcomeKind.REJECTED_BY_OPERATOR: 3,
            LauncherOutcomeKind.OPERATOR_DECISION_REQUIRED: 0,
            LauncherOutcomeKind.INCONCLUSIVE: 4,
            LauncherOutcomeKind.REFUSED: 5,
        }


def test_direct_loader_new_percentage_modes_match_api_and_normal_loader(tmp_path):
    from backend.tests.test_pipeline_config import (
        test_percentage_joint_oat_api_and_both_loaders_preserve_pinned_bytes,
    )

    test_percentage_joint_oat_api_and_both_loaders_preserve_pinned_bytes(tmp_path)


def test_direct_loader_legacy_bytes_remain_dataclass_canonical():
    import json

    from rtb.serialization import canonical_config_json

    raw = _valid_config()
    loaded = load_pipeline_configs(raw)
    rebuilt = load_pipeline_configs(json.loads(json.dumps(raw)))
    for name in ("optimization", "sensitivity", "walk_forward", "monte_carlo"):
        assert canonical_config_json(getattr(loaded, name)) == canonical_config_json(
            getattr(rebuilt, name)
        )
        assert "mode" not in json.loads(canonical_config_json(getattr(loaded, name)))
