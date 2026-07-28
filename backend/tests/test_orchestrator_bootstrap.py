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
from typing import Any

import pytest

from rtb.campaign.errors import CampaignRuntimeOrderingError
from rtb.campaign.states import CandidateState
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
)
from rtb.orchestrator.errors import (
    ArtifactMissingError,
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
    WalkForwardConfig,
    default_oos_criterion,
)
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.errors import DuplicateMagicNumberError
from rtb.storage.repositories import Strategy, StrategyRepository
from rtb.walkforward.errors import WalkForwardError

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
    "optimization": {"axes": [{"name": "period", "step": 1.0}]},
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


class TestOosCriterionResolution:
    def test_default_oos_criterion_resolves_when_key_is_absent(self) -> None:
        result = load_pipeline_configs(_valid_config())

        assert result.oos_criterion is default_oos_criterion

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

    def test_d9_edge_case_nonretryable_after_retryable_misreports_hint_but_failure_stays_verbatim(
        self,
    ) -> None:
        """Honest pin of the documented D9 edge case (tasks.md 4.4): a
        NONRETRYABLE failure that happens to land on the LAST of
        `max_attempts` total attempts (two prior RETRYABLE failures on
        the SAME step, per `RetryPolicy`'s own accounting) still produces
        `"retry-may-help"`, even though retrying would NOT help -- the
        hint is derived from `attempts >= max_attempts` alone, with no
        visibility into WHICH exception type ended the step. This test
        does not hide that misreport; it pins it, and pins that
        `failure`'s raw text survives unchanged regardless."""
        outcome = PipelineOutcome(
            kind=OutcomeKind.INCONCLUSIVE,
            final_state="BACKTESTED",
            failure="InsufficientTradesError: fewer than 5 trades in the Monte Carlo resample",
            attempts=3,
        )

        doc, _exit_code = outcome_to_document(
            outcome, candidate_id="c1", campaign_id="camp1", strategy=None, max_attempts=3
        )

        assert doc["retry_hint"] == "retry-may-help"
        assert doc["failure"] == outcome.failure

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
            LauncherOutcomeKind.INCONCLUSIVE: 4,
            LauncherOutcomeKind.REFUSED: 5,
        }
