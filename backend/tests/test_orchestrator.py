"""Acceptance coverage for the PRE-DISPATCH target-owned strategy magic
(feature `reusable-strategy-library`, work unit T4b, part 2).

WHAT THIS FILE PINS, and why each item is worth a test:

- every native dispatch of one candidate carries the TARGET's own
  `magic_number` -- on the Model1 `run_backtest_fn` seam (which the driver's own
  steps AND the optimization / sensitivity / walk-forward runners all dispatch
  through) and on the `parameters` a Model4 professional producer turns into its
  reservation and its tester run;
- a `parameters` map that already names a DIFFERENT magic is refused rather than
  overwritten, because a value nobody legitimate put there means something
  upstream already decided an identity;
- a design that is NOT a reused library version stays byte-identical: no link,
  no magic, and `deps` is the same object the caller passed;
- that includes an ORDINARY candidate that HAS a persisted candidate->design
  row: the row alone is not a reuse, so its drive continues on the authority's
  own absence proof whether or not `CandidateArtifacts.design_id` is present,
  while a real reuse still refuses a missing or mismatched report label;
- a candidate whose provisioned identity disagrees with the identity the drive
  is being run under is refused BEFORE any dispatch, with an
  `InputBindingError` and an empty dispatch record.

Every fixture is a temporary database. No MT5, no real terminal, no campaign
drive against production state and no out-of-sample look.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

import rtb.orchestrator.models as orchestrator_models
from rtb.campaign.machine import transition
from rtb.campaign.staged_optimization_gate import (
    _project_reused_magic_from_winner,
)
from rtb.campaign.states import CandidateState
from rtb.orchestrator.driver import (
    _dispatch_parameters,
    _reused_target_magic,
    _target_owned_dispatch_deps,
    _with_target_owned_magic,
    _with_target_owned_magic_producer,
)
from rtb.orchestrator.errors import InputBindingError, UnusableRobustnessConfigError
from rtb.orchestrator.preflight import verify_robustness_config_usable
from rtb.storage.ingest import StrategyBinding
from rtb.storage.repositories import StrategyRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.strategy_library.materialization import (
    StrategyMagicBindingRefusedError,
    StrategyReuseMagicAuthority,
)
from tests.test_orchestrator_driver import (
    _OPTIMIZATION_GRID_SIZE,
    _SAFE_USAGE,
    FakeTester,
    _advance_candidate,
    _artifacts,
    _bind_professional_profile,
    _make_campaign,
    _make_profitable_report,
    _optimization_probe_report,
    _run,
)
from tests.test_orchestrator_driver import _make_candidate as _make_unlinked_candidate
from tests.test_strategy_library_materialization import (
    _NOW,
    _SYMBOL,
    _TARGET_DESIGN_ID,
    _TARGET_STRATEGY_ID,
    _TIMEFRAME,
    _effective_inputs,
    _library_repository,
    _qualified_env,
    _register_target,
    _target_design,
)
from tests.test_strategy_library_preview import _CAMPAIGN_ID, _DESIGN_ID

_MAGIC = 9_100_001


def _make_candidate(*args, **kwargs):
    candidate = _make_unlinked_candidate(*args, **kwargs)
    if candidate.state != CandidateState.GENERATED.value:
        candidate, _ = _advance_candidate(
            args[0],
            campaign=kwargs["campaign"],
            candidate=candidate,
            strategy=kwargs["strategy"],
            target=CandidateState.GENERATED,
        )
    repository = StrategyDesignRepository(args[0])
    design = repository.get(_TARGET_DESIGN_ID)
    if design is not None:
        from rtb.flow.models import StrategyDesign
        from rtb.storage.campaigns import CandidateRepository

        declaration = StrategyDesign.model_validate_json(design.design_json)
        declared_defaults = {
            parameter.name: parameter.default for parameter in declaration.parameters
        }
        args[0].execute(
            "UPDATE candidates SET params_json=? WHERE id=?",
            (json.dumps(declared_defaults, sort_keys=True), candidate.id),
        )
        candidate = CandidateRepository(args[0]).get(candidate.candidate_id)
    if design is not None and design.status == "DRAFTED":
        repository.finalize_generated(
            design_id=_TARGET_DESIGN_ID,
            candidate_id=candidate.id,
            code_sha256="a" * 64,
            finalized_at_utc=_NOW,
        )
        from rtb.storage.strategy_library import (
            StrategyLibrary,
            StrategyLibraryArtifactStore,
            StrategyLibraryPublicationRepository,
        )

        links = StrategyLibraryPublicationRepository(args[0])
        preliminary = links.get_evaluation_link(f"reuse-{_TARGET_DESIGN_ID}")
        if preliminary is not None:
            writer = StrategyLibrary(
                args[0], artifacts=StrategyLibraryArtifactStore("unused-library-root")
            ).repository
            writer.register_evaluation_link(
                evaluation_link_id=(
                    f"reuse-{_TARGET_DESIGN_ID}-candidate-{candidate.candidate_id}"
                ),
                version_id=preliminary.version_id,
                effective_inputs=json.loads(preliminary.effective_inputs_json),
                created_at_utc=_NOW,
                campaign_id=preliminary.campaign_id,
                design_id=_TARGET_DESIGN_ID,
                candidate_id=candidate.id,
                symbol=preliminary.symbol,
                timeframe=preliminary.timeframe,
                native_result_reference=preliminary.native_result_reference,
            )
    return candidate


def _linked_winner(binding, *, FastPeriod: int = 10) -> dict[str, object]:
    values = _effective_inputs(_target_design(), {})
    values["FastPeriod"] = FastPeriod
    values["InpMagicNumber"] = binding.magic_number
    return values


def _provisioned_reuse(tmp_path: Path):
    """A campaign, a DRAFTED design and the TARGET-owned identity a reuse owns.

    Provisioning goes through the authority itself -- the same call a completed
    materialization makes -- so the binding under test is the real one, resolved
    from the design's own declaration and the existing allocation rule.

    The DESIGN lives in a campaign of its own, deliberately: the reuse library
    fixture's campaign carries the strict limits a campaign-creation request
    declares, and a driven pipeline needs the generous ones. It is also NOT
    profile-bound, so the legacy Model1 route is the one that runs.
    """
    env = _qualified_env(tmp_path, bind_profile=False)
    campaign = _make_campaign(env.conn, campaign_id="camp_reuse_pipeline")
    _register_target(env, campaign_row_id=campaign.id)
    version = _library_repository(env).get_version(env.version_id)
    assert version is not None
    authority = StrategyReuseMagicAuthority(env.conn)
    binding = authority.provision(
        design_id=_TARGET_DESIGN_ID,
        version_id=version.version_id,
        manifest_sha256=version.manifest_sha256,
        effective_inputs=_effective_inputs(_target_design(), {}),
        now_utc=_NOW,
    )
    strategy = StrategyRepository(env.conn).get(_TARGET_STRATEGY_ID, 1)
    return env, campaign, strategy, binding


class TestTheDispatchInputMapCarriesTheTargetOwnedMagic:
    def test_the_magic_is_overlaid_without_touching_the_declared_parameters(
        self,
    ) -> None:
        parameters = {"FastPeriod": 10, "InpRiskPerTrade": 0.0}

        effective = _dispatch_parameters(parameters, _MAGIC)

        assert effective == {
            "FastPeriod": 10,
            "InpRiskPerTrade": 0.0,
            "InpMagicNumber": _MAGIC,
        }
        assert "InpMagicNumber" not in parameters

    def test_the_same_magic_left_in_the_parameters_is_kept(self) -> None:
        parameters = {"FastPeriod": 10, "InpMagicNumber": _MAGIC}

        assert _dispatch_parameters(parameters, _MAGIC)["InpMagicNumber"] == _MAGIC

    def test_a_disagreeing_magic_in_the_parameters_is_refused(self) -> None:
        with pytest.raises(InputBindingError) as refused:
            _dispatch_parameters({"InpMagicNumber": _MAGIC + 1}, _MAGIC)

        assert "target-owned strategy identity" in str(refused.value)


class TestTheTesterSeamsCarryTheMagic:
    def test_the_backtest_seam_overlays_the_magic_on_every_dispatch(self) -> None:
        seen: list[dict[str, object]] = []

        def run_backtest_fn(approved, ex5_path, *, inputs=None, **kwargs):
            seen.append(dict(inputs or {}))
            return ex5_path

        dispatch = _with_target_owned_magic(run_backtest_fn, _MAGIC)
        dispatch("approved", Path("ea.ex5"), symbol="EURUSD", inputs={"FastPeriod": 10})
        dispatch("approved", Path("ea.ex5"), symbol="EURUSD")

        assert seen == [{"FastPeriod": 10, "InpMagicNumber": _MAGIC}, {"InpMagicNumber": _MAGIC}]

    def test_the_producer_seam_overlays_the_magic_on_its_parameters(self) -> None:
        seen: list[dict[str, object]] = []

        def producer(*, conn, parameters, now_fn):
            seen.append(dict(parameters))
            return "produced"

        produce = _with_target_owned_magic_producer(producer, _MAGIC)
        assert produce(conn=None, parameters={"FastPeriod": 10}, now_fn=None) == "produced"
        assert seen == [{"FastPeriod": 10, "InpMagicNumber": _MAGIC}]

    def test_an_absent_producer_stays_absent(self) -> None:
        assert _with_target_owned_magic_producer(None, _MAGIC) is None

    def test_the_composed_deps_wrap_both_families_and_nothing_else(self) -> None:
        seen: list[dict[str, object]] = []

        def run_backtest_fn(approved, ex5_path, *, inputs=None, **kwargs):
            seen.append(dict(inputs or {}))
            return ex5_path

        def producer(*, conn, parameters, now_fn):
            seen.append(dict(parameters))
            return "produced"

        original = orchestrator_models.TesterDeps(
            run_backtest_fn=run_backtest_fn,
            final_oos_fn=producer,
        )

        composed = _target_owned_dispatch_deps(original, magic_number=_MAGIC)

        assert composed.parse_report_fn is original.parse_report_fn
        assert composed.compile_ea_fn is original.compile_ea_fn
        assert composed.causal_producer_fn is None
        composed.run_backtest_fn("approved", Path("ea.ex5"), inputs={"FastPeriod": 10})
        assert composed.final_oos_fn(
            conn=None, parameters={"FastPeriod": 10}, now_fn=None
        ) == "produced"
        assert seen == [
            {"FastPeriod": 10, "InpMagicNumber": _MAGIC},
            {"FastPeriod": 10, "InpMagicNumber": _MAGIC},
        ]


class TestReuseGuardedBoundary:
    def test_model1_rechecks_after_budget_callback_for_each_grid_dispatch(
        self, tmp_path: Path,
    ) -> None:
        import hashlib
        import sqlite3
        from types import SimpleNamespace

        from rtb.orchestrator.reuse_dispatch_guard import ReuseGuardedBoundary

        database = tmp_path / "reuse.db"
        conn = sqlite3.connect(database)
        binary = tmp_path / "staged.ex5"
        binary.write_bytes(b"first binary")
        expected = hashlib.sha256(binary.read_bytes()).hexdigest()
        budget_calls: list[str] = []
        tester_calls: list[int] = []

        def verify(kwargs):
            assert conn.execute("SELECT name FROM sqlite_master").fetchone() is None
            current = hashlib.sha256(kwargs["artifacts"].ex5_path.read_bytes()).hexdigest()
            if current != expected:
                raise InputBindingError("linked reuse EX5 provenance changed")

        def tester_boundary(**kwargs):
            kwargs["before_dispatch"]()
            tester_calls.append(len(tester_calls) + 1)
            if len(tester_calls) == 1:
                binary.write_bytes(b"tampered between grid points")
            return "measured"

        boundary = ReuseGuardedBoundary(
            SimpleNamespace(execute_exploratory=tester_boundary), verify,
        )
        artifacts = SimpleNamespace(ex5_path=binary)
        boundary.execute_exploratory(
            artifacts=artifacts,
            before_dispatch=lambda: budget_calls.append("reserved"),
        )
        with pytest.raises(InputBindingError, match="provenance changed"):
            boundary.execute_exploratory(
                artifacts=artifacts,
                before_dispatch=lambda: budget_calls.append("reserved"),
            )
        assert budget_calls == ["reserved", "reserved"]
        assert tester_calls == [1]
        conn.close()

    def test_model4_tamper_refuses_before_external_tester(self, tmp_path: Path) -> None:
        from types import SimpleNamespace

        from rtb.orchestrator.reuse_dispatch_guard import ReuseGuardedBoundary

        binary = tmp_path / "staged.ex5"
        binary.write_bytes(b"authenticated")
        expected = binary.read_bytes()
        calls: list[str] = []

        def verify(kwargs):
            if kwargs["artifacts"].ex5_path.read_bytes() != expected:
                raise InputBindingError("linked reuse EX5 provenance changed")

        def tester_boundary(**kwargs):
            kwargs["before_dispatch"]()
            calls.append("tester")

        # Special methods are resolved on the type, so use a callable boundary.
        class CallableBoundary:
            def __call__(self, **kwargs):
                tester_boundary(**kwargs)

        boundary = ReuseGuardedBoundary(CallableBoundary(), verify)
        binary.write_bytes(b"tampered before Model4")
        with pytest.raises(InputBindingError, match="provenance changed"):
            boundary(artifacts=SimpleNamespace(ex5_path=binary))
        assert calls == []


class TestOptimizationWinnerProjection:
    def test_exact_staged_worker_refuses_missing_authenticated_ex5(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from types import SimpleNamespace

        from rtb.orchestrator import staged_execution
        from rtb.storage.campaigns import CandidateRepository
        from rtb.storage.evidence import StagedAttemptAdmissionKind

        env, campaign, strategy, binding = _provisioned_reuse(tmp_path)
        candidate = _make_candidate(
            env.conn, campaign=campaign, candidate_id="cand_staged_worker_magic",
            strategy=strategy,
        )
        env.conn.execute("UPDATE candidates SET state='BACKTESTED' WHERE id=?", (candidate.id,))
        candidate = CandidateRepository(env.conn).get(candidate.candidate_id)
        dispatch = SimpleNamespace(
            dispatch_id="d" * 64, candidate_id=candidate.id, stage="DECISIVE_MODEL4",
            point_ordinal=0, attempt_ordinal=1,
            identity_json=json.dumps({
                "professional_ordinal": 1,
                "parameters": {"period": 14, "InpMagicNumber": binding.magic_number},
            }),
        )
        repository = SimpleNamespace(get_dispatch=lambda _dispatch_id: dispatch)
        monkeypatch.setattr(staged_execution, "current_version", lambda _conn: 1)
        monkeypatch.setattr(staged_execution, "latest_version", lambda: 1)
        monkeypatch.setattr(staged_execution, "verify_migration_attestation", lambda _conn: None)
        monkeypatch.setattr(
            staged_execution, "require_campaign_execution_fidelity",
            lambda *_a, **_k: None,
        )
        monkeypatch.setattr(
            staged_execution, "OperatorJobRepository",
            lambda _conn: SimpleNamespace(active_drive=lambda **_kwargs: None),
        )
        monkeypatch.setattr(
            staged_execution, "StagedOptimizationRepository", lambda _conn: repository,
        )
        monkeypatch.setattr(
            staged_execution, "resolve_staged_attempt",
            lambda *_a, **_k: SimpleNamespace(
                dispatch=dispatch, outcome=None, claimed_uncommitted=False,
                admission=StagedAttemptAdmissionKind.CURRENT_LIVE,
            ),
        )
        counts = {"global_results": 0, "target_results": 0,
                  "target_dispatch_owners": 0, "target_final_owners": 0,
                  "target_final_bindings": 0}
        monkeypatch.setattr(staged_execution, "_oos_counts", lambda *_a: counts)
        monkeypatch.setattr(staged_execution, "_report_guard", lambda *_a: None)
        captured: list[dict[str, object]] = []
        monkeypatch.setattr(
            staged_execution, "build_optimization_producer",
            lambda *_a, **_k: lambda **kwargs: captured.append(kwargs["parameters"]) or "executed",
        )
        args = SimpleNamespace(
            dispatch_id=dispatch.dispatch_id,
            profile_sha256="a" * 64,
            loaded_profile=SimpleNamespace(
                sha256="a" * 64, profile=SimpleNamespace(execution_fidelity=None),
            ),
            terminal_id="research_01",
        )

        with pytest.raises(staged_execution.StagedExecutionRefusal, match="no staged EX5"):
            staged_execution.execute_exact_dispatch(
                env.conn, args=args, approved=None, campaign=campaign, candidate=candidate,
                artifacts=None, configs=SimpleNamespace(optimization=object()), boundary=object(),
            )

        assert captured == []
        assert "InpMagicNumber" not in json.loads(
            CandidateRepository(env.conn).get(candidate.candidate_id).params_json
        )

    def test_profile_bound_loss_reconstructs_authenticated_full_grid(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from rtb.campaign import staged_optimization_gate as gate
        from rtb.optimization.config import OptimizationAxis, OptimizationConfig

        env, campaign, strategy, binding = _provisioned_reuse(tmp_path)
        candidate = _make_candidate(
            env.conn, campaign=campaign, candidate_id="cand_grid_loss_magic",
            strategy=strategy,
        )
        _bind_professional_profile(env.conn, campaign)
        config = OptimizationConfig(
            axes=(OptimizationAxis(name="FastPeriod", step=1, n_steps=1),),
        )
        from types import SimpleNamespace

        from rtb.storage.campaigns import (
            CandidateCausalAuthorityRepository,
            ExecutionProfileRepository,
        )
        from rtb.storage.generation_attempts import GenerationAttemptRepository

        runtime = ExecutionProfileRepository(env.conn).runtime_projection(
            ExecutionProfileRepository(env.conn).project_for_campaign(campaign.id).profile_id
        )
        monkeypatch.setattr(
            GenerationAttemptRepository, "selected",
            lambda _self, _key: SimpleNamespace(attempt_id="generation-1"),
        )
        monkeypatch.setattr(
            GenerationAttemptRepository, "code_sha256", lambda *_args: "c" * 64,
        )
        monkeypatch.setattr(
            CandidateCausalAuthorityRepository, "get",
            lambda _self, _candidate_id: SimpleNamespace(
                candidate_key=candidate.candidate_id, campaign_id=candidate.campaign_id,
                code_sha256="c" * 64,
                runtime_profile_sha256=runtime.runtime_profile_sha256,
                campaign_profile_sha256=runtime.campaign_profile_sha256,
            ),
        )
        captured: list[tuple[dict[str, object], ...]] = []
        monkeypatch.setattr(
            gate, "require_staged_screening_loss",
            lambda _conn, _id, points, _minimum, _root, _expected: captured.append(points) or (),
        )

        gate.require_profile_bound_optimization_loss(
            env.conn, candidate, config, tmp_path,
        )

        assert len(captured) == 1
        assert [point["InpMagicNumber"] for point in captured[0]] == [
            binding.magic_number, binding.magic_number, binding.magic_number,
        ]
        assert "InpMagicNumber" not in json.loads(candidate.params_json)

    def test_profile_bound_loss_refuses_mismatched_reconstructed_magic(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from rtb.campaign import staged_optimization_gate as gate
        from rtb.optimization.config import OptimizationAxis, OptimizationConfig
        from rtb.storage.campaigns import CandidateRepository

        env, campaign, strategy, binding = _provisioned_reuse(tmp_path)
        candidate = _make_candidate(
            env.conn, campaign=campaign, candidate_id="cand_grid_loss_wrong_magic",
            strategy=strategy,
        )
        _bind_professional_profile(env.conn, campaign)
        env.conn.execute(
            "UPDATE candidates SET params_json=? WHERE id=?",
            (
                json.dumps({**_linked_winner(binding), "InpMagicNumber": binding.magic_number + 1}),
                candidate.id,
            ),
        )
        candidate = CandidateRepository(env.conn).get(candidate.candidate_id)
        config = OptimizationConfig(
            axes=(OptimizationAxis(name="FastPeriod", step=1, n_steps=1),),
        )
        monkeypatch.setattr(
            gate, "require_staged_screening_loss",
            lambda *_a: pytest.fail("mismatched native magic reached grid-loss validation"),
        )

        with pytest.raises(ValueError, match="authenticated native magic"):
            gate.require_profile_bound_optimization_loss(env.conn, candidate, config, tmp_path)

    def test_unlinked_reconstruction_does_not_add_magic(self, tmp_path: Path) -> None:
        from rtb.campaign.staged_optimization_gate import (
            _restore_reused_magic_for_reconstruction,
        )
        from rtb.storage.repositories import StrategyRepository

        env = _qualified_env(tmp_path)
        campaign = _make_campaign(env.conn, campaign_id="camp_unlinked_reconstruction")
        strategy = StrategyRepository(env.conn).register(
            strategy_id="unlinked-reconstruction", version=1, magic_number=_MAGIC,
            symbol=_SYMBOL, timeframe=_TIMEFRAME, created_at_utc=_NOW,
        )
        candidate = _make_unlinked_candidate(
            env.conn, campaign=campaign, candidate_id="cand_unlinked_reconstruction",
            strategy=strategy,
        )
        parameters = json.loads(candidate.params_json)

        assert _restore_reused_magic_for_reconstruction(
            env.conn, candidate, parameters,
        ) == parameters

    def test_funnel_gate_persists_clean_candidate_and_best_but_keeps_result_full(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from types import SimpleNamespace

        from rtb.campaign.staged_optimization_gate import evaluate_funnel_selection_gate
        from rtb.optimization.models import FunnelSelectionResult
        from rtb.storage.campaigns import CandidateRepository, OptimizationResultRepository
        from rtb.storage.evidence import StagedOptimizationRepository

        env, campaign, strategy, binding = _provisioned_reuse(tmp_path)
        candidate = _make_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_funnel_projection_commit",
            strategy=strategy,
        )
        env.conn.execute(
            "UPDATE candidates SET state='BACKTESTED' WHERE id=?", (candidate.id,)
        )
        candidate = CandidateRepository(env.conn).get(candidate.candidate_id)
        _bind_professional_profile(env.conn, campaign)
        winner = _linked_winner(binding)
        plan = StagedOptimizationRepository(env.conn).append_plan(
            candidate.id,
            json.dumps(
                {
                    "schema_version": 3,
                    "selection_only": True,
                    "promotion_policy": {"objective_name": "mar-v1"},
                    "points": [winner],
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
            _NOW,
        )
        env.conn.execute(
            "INSERT INTO staged_promotions VALUES (?,?,?,?,?,?,?)",
            (
                candidate.id,
                plan.plan_sha256,
                "d" * 64,
                json.dumps({"objective_name": "mar-v1"}),
                json.dumps({"shortlist": [winner]}),
                "b" * 64,
                _NOW,
            ),
        )
        result = FunnelSelectionResult(
            plan_sha256=plan.plan_sha256,
            promotion_sha256="b" * 64,
            winner_ordinal=0,
            winner_parameters_json=json.dumps(winner, sort_keys=True),
            selection_root_sha256="c" * 64,
        )
        shortlist = [
            SimpleNamespace(
                ordinal=0,
                parameters_json=result.winner_parameters_json,
                quantized_objective="1.25",
            )
        ]
        monkeypatch.setattr(
            "rtb.campaign.staged_optimization_gate.reconstruct_funnel_selection",
            lambda *_args: (
                {"promotion_policy": {"objective_name": "mar-v1"}},
                SimpleNamespace(shortlist=shortlist),
            ),
        )

        updated = evaluate_funnel_selection_gate(
            env.conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            usage=_SAFE_USAGE,
            now_utc=_NOW,
        )

        stored_candidate = CandidateRepository(env.conn).get(candidate.candidate_id)
        best = OptimizationResultRepository(env.conn).latest_passed(candidate.id)
        assert "InpMagicNumber" not in json.loads(stored_candidate.params_json)
        assert "InpMagicNumber" not in json.loads(best.best_params_json)
        assert "InpMagicNumber" not in json.loads(updated.params_json)
        stored_result = env.conn.execute(
            "SELECT result_json FROM staged_selection_results WHERE candidate_id=?",
            (candidate.id,),
        ).fetchone()[0]
        assert json.loads(stored_result)["winner_parameters_json"] == (
            result.winner_parameters_json
        )

    def test_native_magic_is_rejected_as_an_optimization_axis(self, tmp_path: Path) -> None:
        from types import SimpleNamespace

        env = _qualified_env(tmp_path)
        campaign = _make_campaign(env.conn, campaign_id="camp_magic_axis")
        strategy = StrategyRepository(env.conn).register(
            strategy_id="magic-axis-h1",
            version=1,
            magic_number=_MAGIC,
            symbol=_SYMBOL,
            timeframe=_TIMEFRAME,
            created_at_utc=_NOW,
        )
        candidate = _make_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_magic_axis",
            strategy=strategy,
        )
        configs = SimpleNamespace(
            optimization=SimpleNamespace(axes=(SimpleNamespace(name="InpMagicNumber"),))
        )

        with pytest.raises(UnusableRobustnessConfigError, match="native tester identity"):
            verify_robustness_config_usable(
                env.conn, candidate=candidate, configs=configs
            )

    def test_legacy_staged_gate_persists_clean_candidate_and_best_but_keeps_result_full(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from rtb.campaign.staged_optimization_gate import evaluate_staged_optimization_gate
        from rtb.optimization.models import StagedOptimizationResult
        from rtb.storage.campaigns import CandidateRepository, OptimizationResultRepository
        from rtb.storage.evidence import StagedOptimizationRepository

        env, campaign, strategy, binding = _provisioned_reuse(tmp_path)
        candidate = _make_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_staged_projection_commit",
            strategy=strategy,
        )
        env.conn.execute(
            "UPDATE candidates SET state='BACKTESTED' WHERE id=?", (candidate.id,)
        )
        candidate = CandidateRepository(env.conn).get(candidate.candidate_id)
        _bind_professional_profile(env.conn, campaign)
        winner = _linked_winner(binding)
        plan = StagedOptimizationRepository(env.conn).append_plan(
            candidate.id,
            json.dumps(
                {
                    "schema_version": 3,
                    "selection_only": False,
                    "promotion_policy": {"objective_name": "mar-v1"},
                    "points": [winner],
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
            _NOW,
        )
        env.conn.execute(
            "INSERT INTO staged_promotions VALUES (?,?,?,?,?,?,?)",
            (
                candidate.id,
                plan.plan_sha256,
                "d" * 64,
                json.dumps({"objective_name": "mar-v1"}),
                json.dumps({"shortlist": [winner]}),
                "b" * 64,
                _NOW,
            ),
        )
        result = StagedOptimizationResult(
            plan_sha256=plan.plan_sha256,
            promotion_sha256="b" * 64,
            winner_ordinal=0,
            winner_parameters_json=json.dumps(winner, sort_keys=True),
            decisive_root_sha256="c" * 64,
        )
        decisive = [
            {
                "ordinal": 0,
                "parameters_json": result.winner_parameters_json,
                "objective": 1.25,
            }
        ]
        monkeypatch.setattr(
            "rtb.campaign.staged_optimization_gate.reconstruct_staged_optimization",
            lambda *_args: (
                {"promotion_policy": {"objective_name": "mar-v1"}},
                decisive,
                0,
            ),
        )

        updated = evaluate_staged_optimization_gate(
            env.conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            usage=_SAFE_USAGE,
            now_utc=_NOW,
        )

        stored_candidate = CandidateRepository(env.conn).get(candidate.candidate_id)
        best = OptimizationResultRepository(env.conn).latest_passed(candidate.id)
        assert "InpMagicNumber" not in json.loads(stored_candidate.params_json)
        assert "InpMagicNumber" not in json.loads(best.best_params_json)
        assert "InpMagicNumber" not in json.loads(updated.params_json)
        stored_result = env.conn.execute(
            "SELECT result_json FROM staged_decisive_results WHERE candidate_id=?",
            (candidate.id,),
        ).fetchone()[0]
        assert json.loads(stored_result)["winner_parameters_json"] == (
            result.winner_parameters_json
        )

    def test_linked_reuse_projects_only_its_authenticated_native_magic(
        self, tmp_path: Path
    ) -> None:
        env, campaign, strategy, binding = _provisioned_reuse(tmp_path)
        candidate = _make_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_winner_projection",
            strategy=strategy,
        )

        projected = _project_reused_magic_from_winner(
            env.conn, candidate, _linked_winner(binding)
        )

        assert projected == {"FastPeriod": 10}

    def test_linked_reuse_refuses_a_winner_with_another_magic(self, tmp_path: Path) -> None:
        env, campaign, strategy, binding = _provisioned_reuse(tmp_path)
        candidate = _make_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_winner_wrong_magic",
            strategy=strategy,
        )

        with pytest.raises(ValueError, match="native magic"):
            _project_reused_magic_from_winner(
                env.conn, candidate,
                {**_linked_winner(binding), "InpMagicNumber": binding.magic_number + 1},
            )

    def test_unlinked_parameters_are_not_projected(self, tmp_path: Path) -> None:
        env = _qualified_env(tmp_path)
        campaign = _make_campaign(env.conn, campaign_id="camp_unlinked_projection")
        strategy = StrategyRepository(env.conn).register(
            strategy_id="unlinked-projection-h1",
            version=1,
            magic_number=_MAGIC,
            symbol=_SYMBOL,
            timeframe=_TIMEFRAME,
            created_at_utc=_NOW,
        )
        candidate = _make_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_unlinked_projection",
            strategy=strategy,
        )
        winner = {"FastPeriod": 10, "InpMagicNumber": _MAGIC}

        assert _project_reused_magic_from_winner(env.conn, candidate, winner) == winner


class TestTheReusedDesignsProvisionedIdentityIsResolved:
    def test_a_design_without_a_reuse_link_stays_authored(self, tmp_path: Path) -> None:
        env = _qualified_env(tmp_path)
        _register_target(env)
        strategy = StrategyRepository(env.conn).register(
            strategy_id="authored-target-h1",
            version=1,
            magic_number=_MAGIC,
            symbol=_SYMBOL,
            timeframe=_TIMEFRAME,
            created_at_utc=_NOW,
        )
        candidate = _make_candidate(
            env.conn,
            campaign=env.campaign,
            candidate_id="cand_authored_lookup",
            strategy=strategy,
        )

        resolved = _reused_target_magic(
            env.conn,
            artifacts=dataclasses.replace(_artifacts(), design_id=_TARGET_DESIGN_ID),
            candidate=candidate,
            binding=StrategyBinding(
                strategy.strategy_id,
                strategy.version,
                strategy.magic_number,
                _SYMBOL,
                _TIMEFRAME,
            ),
        )

        assert resolved is None

    def test_a_pending_reuse_marker_blocks_driver_identity_resolution(
        self, tmp_path: Path
    ) -> None:
        env = _qualified_env(tmp_path, bind_profile=False)
        campaign = _make_campaign(env.conn, campaign_id="camp_pending_reuse_driver")
        _register_target(env, campaign_row_id=campaign.id)
        version = _library_repository(env).get_version(env.version_id)
        assert version is not None
        _library_repository(env).register_pending_reuse_marker(
            design_id=_TARGET_DESIGN_ID,
            version_id=version.version_id,
            manifest_sha256=version.manifest_sha256,
            source_sha256=version.source_sha256,
            created_at_utc=_NOW,
        )
        strategy = StrategyRepository(env.conn).register(
            strategy_id=_TARGET_STRATEGY_ID,
            version=1,
            magic_number=_MAGIC,
            symbol=_SYMBOL,
            timeframe=_TIMEFRAME,
            created_at_utc=_NOW,
        )
        candidate = _make_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_pending_reuse_driver",
            strategy=strategy,
        )

        with pytest.raises(InputBindingError, match="unresolved library-reuse marker"):
            _reused_target_magic(
                env.conn,
                artifacts=dataclasses.replace(_artifacts(), design_id=_TARGET_DESIGN_ID),
                candidate=candidate,
                binding=StrategyBinding(
                    strategy.strategy_id,
                    strategy.version,
                    strategy.magic_number,
                    _SYMBOL,
                    _TIMEFRAME,
                ),
            )

        assert env.conn.execute(
            "SELECT COUNT(*) FROM strategy_library_evaluation_links WHERE design_id=?",
            (_TARGET_DESIGN_ID,),
        ).fetchone() == (0,)

    def test_a_provisioned_reuse_resolves_its_own_identity(self, tmp_path: Path) -> None:
        env, campaign, strategy, binding = _provisioned_reuse(tmp_path)
        candidate = _make_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_resolved_lookup",
            strategy=strategy,
        )

        resolved = _reused_target_magic(
            env.conn,
            artifacts=dataclasses.replace(_artifacts(), design_id=_TARGET_DESIGN_ID),
            candidate=candidate,
            binding=StrategyBinding(
                strategy.strategy_id,
                strategy.version,
                strategy.magic_number,
                _SYMBOL,
                _TIMEFRAME,
            ),
        )

        assert resolved == binding

    def test_a_drive_under_another_identity_is_refused(self, tmp_path: Path) -> None:
        env, campaign, strategy, _binding = _provisioned_reuse(tmp_path)
        candidate = _make_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_mismatch_lookup",
            strategy=strategy,
        )

        with pytest.raises(InputBindingError) as refused:
            _reused_target_magic(
                env.conn,
                artifacts=dataclasses.replace(_artifacts(), design_id=_TARGET_DESIGN_ID),
                candidate=candidate,
                binding=StrategyBinding(
                    strategy.strategy_id,
                    strategy.version,
                    strategy.magic_number + 1,
                    _SYMBOL,
                    _TIMEFRAME,
                ),
            )

        assert "magic_number differ" in str(refused.value)

    def test_a_drive_in_another_market_is_refused(self, tmp_path: Path) -> None:
        env, campaign, strategy, _binding = _provisioned_reuse(tmp_path)
        candidate = _make_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_market_lookup",
            strategy=strategy,
        )

        with pytest.raises(InputBindingError) as refused:
            _reused_target_magic(
                env.conn,
                artifacts=dataclasses.replace(
                    _artifacts(), design_id=_TARGET_DESIGN_ID, symbol="AUDCAD"
                ),
                candidate=candidate,
                binding=StrategyBinding(
                    strategy.strategy_id,
                    strategy.version,
                    strategy.magic_number,
                    "AUDCAD",
                    _TIMEFRAME,
                ),
            )

        assert "symbol" in str(refused.value)

    def test_a_design_label_that_names_no_row_is_not_a_reuse(self, tmp_path: Path) -> None:
        """`artifacts.design_id` is informational, so an unknown one binds nothing.

        The driver's own provenance for a candidate is its mint, and this field
        is documented as a report label. A design this database does not hold
        therefore has nothing to bind -- while a design it DOES hold is decided
        by the authority, refusals included.
        """
        env, campaign, strategy, _binding = _provisioned_reuse(tmp_path)
        candidate = _make_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_unknown_design",
            strategy=strategy,
        )

        with pytest.raises(InputBindingError, match="authoritatively linked"):
            _reused_target_magic(
                env.conn,
                artifacts=dataclasses.replace(
                    _artifacts(), design_id="20260924-eurusd-h1-absent-001"
                ),
                candidate=candidate,
                binding=StrategyBinding(
                    strategy.strategy_id,
                    strategy.version,
                    strategy.magic_number,
                    _SYMBOL,
                    _TIMEFRAME,
                ),
            )

    def test_a_legacy_candidate_without_a_design_or_reuse_link_stays_supported(
        self, tmp_path: Path
    ) -> None:
        env = _qualified_env(tmp_path)
        campaign = _make_campaign(env.conn, campaign_id="camp_legacy_unlinked")
        strategy = StrategyRepository(env.conn).register(
            strategy_id="legacy-unlinked-h1",
            version=1,
            magic_number=_MAGIC,
            symbol=_SYMBOL,
            timeframe=_TIMEFRAME,
            created_at_utc=_NOW,
        )
        candidate = _make_unlinked_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_legacy_unlinked",
            strategy=strategy,
        )

        resolved = _reused_target_magic(
            env.conn,
            artifacts=dataclasses.replace(_artifacts(), design_id=None),
            candidate=candidate,
            binding=StrategyBinding(
                strategy.strategy_id,
                strategy.version,
                strategy.magic_number,
                _SYMBOL,
                _TIMEFRAME,
            ),
        )

        assert resolved is None

    @pytest.mark.parametrize(
        "reported_label",
        [
            pytest.param(None, id="no-report-label"),
            pytest.param(_DESIGN_ID, id="mismatched-report-label"),
        ],
    )
    def test_an_ordinary_candidate_with_a_design_row_and_no_reuse_link_ignores_the_label(
        self, tmp_path: Path, reported_label: str | None
    ) -> None:
        """A minted candidate ALWAYS has a candidate->design row, so that row
        alone cannot mean "this candidate belongs to a reuse" -- the drive is
        ordinary exactly when NO reuse link records that design as a library
        reuse. And `CandidateArtifacts.design_id` is documented as an
        informational report label, so an ABSENT one, or one naming a
        DIFFERENT real design of the same campaign, must not stop a drive that
        has no reuse link to consult: there is nothing to bind, so `None`.

        `_DESIGN_ID` is the published fixture's own design row -- a real,
        different design in the same campaign, which is the adversarial reading
        of "mismatched": if any label could route a drive, this one would.
        """
        env = _qualified_env(tmp_path)
        _register_target(env)
        strategy = StrategyRepository(env.conn).register(
            strategy_id="ordinary-linked-h1",
            version=1,
            magic_number=_MAGIC,
            symbol=_SYMBOL,
            timeframe=_TIMEFRAME,
            created_at_utc=_NOW,
        )
        candidate = _make_candidate(
            env.conn,
            campaign=env.campaign,
            candidate_id="cand_ordinary_linked",
            strategy=strategy,
        )

        # The honest-absence proof, ASSERTED rather than assumed: the persisted
        # native candidate->design row exists (this is `finalize_generated()`'s
        # own mint binding, not a fixture shortcut) and NOTHING records that
        # design as a library reuse -- no evaluation link for the design or for
        # the candidate, and no unresolved pending-reuse marker. The drive under
        # test is therefore an ordinary authored one, by construction.
        design_record = StrategyDesignRepository(env.conn).get_by_candidate(candidate.id)
        assert design_record is not None
        assert design_record.design_id == _TARGET_DESIGN_ID
        assert env.conn.execute(
            "SELECT COUNT(*) FROM strategy_library_evaluation_links "
            "WHERE design_id=? OR candidate_id=?",
            (_TARGET_DESIGN_ID, candidate.id),
        ).fetchone() == (0,)
        assert env.conn.execute(
            "SELECT COUNT(*) FROM strategy_library_pending_reuses WHERE design_id=?",
            (_TARGET_DESIGN_ID,),
        ).fetchone() == (0,)

        resolved = _reused_target_magic(
            env.conn,
            artifacts=dataclasses.replace(_artifacts(), design_id=reported_label),
            candidate=candidate,
            binding=StrategyBinding(
                strategy.strategy_id,
                strategy.version,
                strategy.magic_number,
                _SYMBOL,
                _TIMEFRAME,
            ),
        )

        assert resolved is None

    def test_a_missing_artifact_design_label_for_a_linked_candidate_is_refused(
        self, tmp_path: Path
    ) -> None:
        env, campaign, strategy, binding = _provisioned_reuse(tmp_path)
        candidate = _make_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_missing_design_label",
            strategy=strategy,
        )

        with pytest.raises(InputBindingError, match="missing or mismatched design label"):
            _reused_target_magic(
                env.conn,
                artifacts=dataclasses.replace(_artifacts(), design_id=None),
                candidate=candidate,
                binding=StrategyBinding(
                    strategy.strategy_id,
                    strategy.version,
                    binding.magic_number,
                    _SYMBOL,
                    _TIMEFRAME,
                ),
            )

    def test_a_library_link_cannot_be_borrowed_by_an_unlinked_candidate(
        self, tmp_path: Path
    ) -> None:
        env, campaign, strategy, binding = _provisioned_reuse(tmp_path)
        candidate = _make_unlinked_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_forged_reuse_label",
            strategy=strategy,
        )

        with pytest.raises(InputBindingError, match="no persisted candidate-to-design binding"):
            _reused_target_magic(
                env.conn,
                artifacts=dataclasses.replace(_artifacts(), design_id=_TARGET_DESIGN_ID),
                candidate=candidate,
                binding=StrategyBinding(
                    strategy.strategy_id,
                    strategy.version,
                    binding.magic_number,
                    _SYMBOL,
                    _TIMEFRAME,
                ),
            )

    def test_a_minted_reuse_without_its_candidate_link_is_refused_before_dispatch(
        self, tmp_path: Path
    ) -> None:
        env, campaign, strategy, binding = _provisioned_reuse(tmp_path)
        candidate = _make_unlinked_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_missing_candidate_link",
            strategy=strategy,
        )
        candidate, _ = _advance_candidate(
            env.conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            target=CandidateState.GENERATED,
        )
        StrategyDesignRepository(env.conn).finalize_generated(
            design_id=_TARGET_DESIGN_ID,
            candidate_id=candidate.id,
            code_sha256="a" * 64,
            finalized_at_utc=_NOW,
        )

        with pytest.raises(InputBindingError, match="candidate-bound reuse link"):
            _reused_target_magic(
                env.conn,
                artifacts=dataclasses.replace(_artifacts(), design_id=_TARGET_DESIGN_ID),
                candidate=candidate,
                binding=StrategyBinding(
                    strategy.strategy_id,
                    strategy.version,
                    binding.magic_number,
                    _SYMBOL,
                    _TIMEFRAME,
                ),
            )

    def test_a_mismatched_candidate_link_is_refused_before_dispatch(
        self, tmp_path: Path
    ) -> None:
        env, campaign, strategy, binding = _provisioned_reuse(tmp_path)
        candidate = _make_unlinked_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_mismatched_candidate_link",
            strategy=strategy,
        )
        candidate, _ = _advance_candidate(
            env.conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            target=CandidateState.GENERATED,
        )
        StrategyDesignRepository(env.conn).finalize_generated(
            design_id=_TARGET_DESIGN_ID,
            candidate_id=candidate.id,
            code_sha256="a" * 64,
            finalized_at_utc=_NOW,
        )
        preliminary = _library_repository(env).get_evaluation_link(
            f"reuse-{_TARGET_DESIGN_ID}"
        )
        assert preliminary is not None
        _library_repository(env).register_evaluation_link(
            evaluation_link_id=(
                f"reuse-{_TARGET_DESIGN_ID}-candidate-{candidate.candidate_id}"
            ),
            version_id=preliminary.version_id,
            effective_inputs={"InpMagicNumber": binding.magic_number + 1},
            created_at_utc=_NOW,
            campaign_id=campaign.id,
            design_id=_TARGET_DESIGN_ID,
            candidate_id=candidate.id,
            symbol=preliminary.symbol,
            timeframe=preliminary.timeframe,
        )

        with pytest.raises(InputBindingError, match="candidate-bound reuse link"):
            _reused_target_magic(
                env.conn,
                artifacts=dataclasses.replace(_artifacts(), design_id=_TARGET_DESIGN_ID),
                candidate=candidate,
                binding=StrategyBinding(
                    strategy.strategy_id,
                    strategy.version,
                    binding.magic_number,
                    _SYMBOL,
                    _TIMEFRAME,
                ),
            )

    def test_a_missing_identity_row_for_a_linked_design_is_refused(
        self, tmp_path: Path
    ) -> None:
        env = _qualified_env(tmp_path)
        campaign = _make_campaign(env.conn, campaign_id="camp_reuse_missing_identity")
        _register_target(env, campaign_row_id=campaign.id)
        version = _library_repository(env).get_version(env.version_id)
        assert version is not None
        _library_repository(env).register_evaluation_link(
            evaluation_link_id=f"reuse-{_TARGET_DESIGN_ID}",
            version_id=version.version_id,
            effective_inputs={"InpMagicNumber": _MAGIC},
            created_at_utc=_NOW,
            campaign_id=campaign.id,
            design_id=_TARGET_DESIGN_ID,
            symbol=_SYMBOL,
            timeframe=_TIMEFRAME,
        )
        strategy = StrategyRepository(env.conn).register(
            strategy_id="unprovisioned-target-h1",
            version=1,
            magic_number=_MAGIC,
            symbol=_SYMBOL,
            timeframe=_TIMEFRAME,
            created_at_utc=_NOW,
        )
        candidate = _make_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_missing_identity",
            strategy=strategy,
        )

        with pytest.raises(InputBindingError) as refused:
            _reused_target_magic(
                env.conn,
                artifacts=dataclasses.replace(_artifacts(), design_id=_TARGET_DESIGN_ID),
                candidate=candidate,
                binding=StrategyBinding(
                    strategy.strategy_id,
                    strategy.version,
                    strategy.magic_number,
                    _SYMBOL,
                    _TIMEFRAME,
                ),
            )

        assert "no strategies row exists" in str(refused.value)

    def test_the_authority_itself_refuses_before_the_driver_sees_a_binding(
        self, tmp_path: Path
    ) -> None:
        env = _qualified_env(tmp_path)
        _register_target(env)

        with pytest.raises(StrategyMagicBindingRefusedError) as refused:
            StrategyReuseMagicAuthority(env.conn).dispatch_binding(
                design_id="20260924-eurusd-h1-absent-001",
                campaign_row_id=env.campaign.id,
            )

        assert "is not registered" in str(refused.value)


class TestThePipelineBindsTheMagicAndRefusesOnAMismatch:
    def test_a_reuse_without_its_target_workspace_dispatches_nothing(
        self, tmp_path: Path
    ) -> None:
        env, campaign, strategy, binding = _provisioned_reuse(tmp_path)
        candidate = _make_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_reuse_pipeline",
            strategy=strategy,
        )
        candidate = transition(
            env.conn,
            campaign=campaign,
            candidate=candidate,
            target_state=CandidateState.COMPILED,
            now_utc="2020-03-01T00:00:01Z",
            usage=_SAFE_USAGE,
        )
        fake = FakeTester(
            [_make_profitable_report()]
            + [_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE
            + [_make_profitable_report()]
        )
        artifacts = dataclasses.replace(
            _artifacts(),
            symbol=_SYMBOL,
            period=_TIMEFRAME,
            design_id=_TARGET_DESIGN_ID,
        )

        with pytest.raises(InputBindingError, match="no target workspace root"):
            _run(
                env.conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                deps=fake.deps(),
                artifacts=artifacts,
            )

        assert fake.calls == []

    def test_a_reuse_driven_under_another_magic_dispatches_nothing(
        self, tmp_path: Path
    ) -> None:
        env, campaign, strategy, binding = _provisioned_reuse(tmp_path)
        candidate = _make_candidate(
            env.conn,
            campaign=campaign,
            candidate_id="cand_reuse_mismatch",
            strategy=strategy,
        )
        candidate = transition(
            env.conn,
            campaign=campaign,
            candidate=candidate,
            target_state=CandidateState.COMPILED,
            now_utc="2020-03-01T00:00:01Z",
            usage=_SAFE_USAGE,
        )
        fake = FakeTester([_make_profitable_report()])
        artifacts = dataclasses.replace(
            _artifacts(),
            symbol=_SYMBOL,
            period=_TIMEFRAME,
            design_id=_TARGET_DESIGN_ID,
        )

        with pytest.raises(InputBindingError):
            _run(
                env.conn,
                campaign=campaign,
                candidate=candidate,
                strategy=dataclasses.replace(strategy, magic_number=binding.magic_number + 1),
                deps=fake.deps(),
                artifacts=artifacts,
            )

        assert fake.calls == []


def test_the_provisioned_fixture_uses_a_reuse_campaign() -> None:
    """The fixture above really drives the campaign the reuse was bound to."""
    assert _CAMPAIGN_ID.startswith("2026")
    assert _TARGET_STRATEGY_ID == "reuse-target-h1"


# R1 native reuse/profile regression fixture; external observations only are synthetic.
def _profile_reuse_resume_synthetic_compile_fn(mq5_path: Path) -> Path:
    """Synthetic fixture only: bind bytes to the actual current MQ5 source."""
    import hashlib
    ex5_path = mq5_path.with_suffix(".ex5")
    ex5_path.write_bytes(b'R1-SYNTHETIC-EX5/v1\n' + hashlib.sha256(mq5_path.read_bytes()).digest())
    assert ex5_path.read_bytes() == (
        b'R1-SYNTHETIC-EX5/v1\n' + hashlib.sha256(mq5_path.read_bytes()).digest()
    )
    return ex5_path

def _profile_reuse_resume_prepare_native_upstream(case_root: Path, *, monkeypatch):
    """Future root-only builder; external observations are synthetic DI only.

    No passed evidence, attestation or publication request is supplied by this
    builder. Native verification owns every observation and its subject binding.
    """
    import os

    case_root = case_root.resolve()
    local = case_root / "localappdata"
    assert not local.exists(), "case authority directory must start absent"
    assert os.environ.get("RTB_PROFESSIONAL_EVIDENCE_KEY") == "ab" * 32
    assert not (case_root / "research.db").exists()
    local.mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    # All repository and test-module imports follow the isolation assertions.
    import hashlib
    from copy import deepcopy
    from dataclasses import replace

    from rtb.flow.verification import verify_compile, verify_semantic, verify_smoke, verify_static
    from rtb.storage.campaigns import ExecutionProfileRepository
    from rtb.storage.strategy_library import StrategyLibraryPublicationRepository
    from tests import test_mcp_strategy_library as library
    from tests import test_strategy_library_materialization as materialization
    from tests import test_strategy_library_preview as preview
    from tests import test_strategy_library_publication as publication

    conn = publication.db.connect(":memory:")
    campaign = publication._campaign(conn, campaign_id=preview._CAMPAIGN_ID)
    profile_id, profile_input = preview._store_profile(conn)
    ExecutionProfileRepository(conn).bind_once(
        campaign.id, profile=profile_input, recorded_at_utc=publication._NOW,
    )
    design = publication._design(strategy_id="preview-fixture-strategy").model_copy(
        update={"market": publication.MarketSpec(symbol="EURUSD", timeframe="H1")},
    )
    publication._register(
        conn, case_root, design=design, design_id=preview._DESIGN_ID,
        campaign=campaign, source=library._RETAINED_EMA_SOURCE,
    )
    service = publication._service(conn, case_root)
    workspace = publication.VerificationWorkspace(
        conn=conn, workspace_root=publication._workspace_root(case_root),
        kernel_root=publication.DEFAULT_KERNEL_ROOT,
    )
    smoke_callbacks = []

    def synthetic_smoke(ex5_path, inputs):
        # Native claim MUST already exist before this external observation seam.
        row = conn.execute(
            "SELECT subject_source_sha256, subject_ex5_sha256 FROM "
            "strategy_library_native_smoke_receipts WHERE design_id=? "
            "AND phase='claimed' ORDER BY id DESC LIMIT 1", (preview._DESIGN_ID,),
        ).fetchone()
        assert row is not None, "native smoke must claim its subject before DI"
        assert row[0] == hashlib.sha256(ex5_path.with_suffix(".mq5").read_bytes()).hexdigest()
        assert row[1] == hashlib.sha256(ex5_path.read_bytes()).hexdigest()
        smoke_callbacks.append((row[0], row[1]))
        return publication._default_smoke_fn(ex5_path, inputs)

    deps = publication.VerificationDeps(
        compile_fn=_profile_reuse_resume_synthetic_compile_fn, smoke_fn=synthetic_smoke,
        diagnostic_backtest_fn=publication._default_diagnostic_fn,
    )
    static = verify_static(workspace, design_id=preview._DESIGN_ID)
    assert static["passed"] is True, static
    compiled = verify_compile(workspace, deps, design_id=preview._DESIGN_ID)
    assert compiled["status"] == "ok", compiled
    def smoke_sink(request):
        return service.record_native_smoke_evidence(
            request, now_utc=library._CLOCK,
        )

    smoke = verify_smoke(workspace, deps, design_id=preview._DESIGN_ID,
                         evidence_sink=smoke_sink)
    assert smoke["passed"] is True, smoke
    semantic = verify_semantic(workspace, deps, design_id=preview._DESIGN_ID)
    assert semantic["outcome"] == "VERIFIED", semantic
    # Owned diagnostic metadata only: the complete frozen publication design
    # has FIXED_LOT=0.10, no lot clamps, no risk_per_trade, and max_positions=1.
    # Preserve the narrower 0.01 lot minimum and all other contract fields.
    # Deep-copy both metadata and entries; never mutate shared fixture globals.
    metadata = deepcopy(replace(
        publication._METADATA, supported_inputs=materialization._COMPLETE_CONTRACT,
    ))
    metadata = replace(metadata, supported_inputs=tuple(
        replace(item, maximum=0.1 if item.name == "InpFixedLot" else 0.0)
        if item.name in ("InpFixedLot", "InpRiskPerTrade") else item
        for item in metadata.supported_inputs
    ))
    candidate_id = "20261012-eurusd-h1-r1-upstream-001"
    minted = publication.freeze_and_mint(
        workspace, deps, design_id=preview._DESIGN_ID,
        campaign_id=campaign.campaign_id, candidate_id=candidate_id,
        generation=1, complexity_score=1.0, now_utc=library._CLOCK,
        usage_fn=publication._usage_fn,
        publication_sink=service.mint_publication_sink(metadata=metadata),
    )
    assert minted["status"] == "minted", minted
    # A failed callback is not a terminal PublicationResult. Preserve its
    # entire original payload/cause rather than masking it in the parser.
    assert minted["publication"].get("status") != "failed", minted["publication"]
    result = publication.PublicationResult.from_payload(minted["publication"])
    assert result.version_id is not None, minted
    # Profile mint instruments/recompiles: qualify the actual retained subject,
    # never borrow the pre-mint smoke receipt for its changed source.
    smoke = verify_smoke(workspace, deps, design_id=preview._DESIGN_ID,
                         evidence_sink=smoke_sink)
    assert smoke["passed"] is True, smoke
    qualification = service.qualification_for_version(result.version_id)
    for kind in publication.LIBRARY_CHECK_KINDS:
        assert qualification.state_of(kind) == "passed", qualification
    provenance = service.resolve_provenance(
        design_id=preview._DESIGN_ID, campaign_id=campaign.campaign_id,
        candidate_id=candidate_id,
    )
    assert smoke_callbacks[-1] == (provenance.instrumented_source_sha256, provenance.ex5_sha256)
    assert provenance.authored_source_sha256 == hashlib.sha256(
        library._RETAINED_EMA_SOURCE.encode(),
    ).hexdigest()
    attestation = StrategyLibraryPublicationRepository(conn).native_semantic_attestation(
        provenance.provenance_sha256,
    )
    assert attestation is not None
    assert (attestation.design_id, attestation.campaign_id, attestation.candidate_id) == (
        preview._DESIGN_ID, campaign.campaign_id, candidate_id,
    )
    assert attestation.attestation_sha256 == hashlib.sha256(
        attestation.attestation_json.encode(),
    ).hexdigest()
    env = preview._Env(
        conn=conn, tmp_path=case_root, campaign=campaign, profile_id=profile_id,
        version_id=result.version_id, artifact_root=case_root / "library-artifacts",
        kernel_root=publication.DEFAULT_KERNEL_ROOT,
    )
    assert library._blob_path(env, library._RETAINED_EMA_SOURCE).read_bytes() == (
        library._RETAINED_EMA_SOURCE.encode()
    )
    candidate = publication.CandidateRepository(conn).get(candidate_id)
    assert candidate is not None and candidate.lineage_strategy_id == design.strategy_id
    materialization._register_target(env)
    return env

def _profile_reuse_resume_prepare_materialized_mint(case_root: Path, *, qualified_env, fake_mt5):
    """Direct native materialization/verification/mint, with target-owned inputs.

    fake_mt5 remains an unused compatibility argument: no connection is built.
    No adapter/context, publication qualification seed or caller verdict exists.
    """
    import os

    case_root = case_root.resolve()
    local = case_root / "localappdata"
    assert local.is_dir(), "launcher must create isolated per-case LOCALAPPDATA"
    assert Path(os.environ["LOCALAPPDATA"]).resolve() == local
    assert os.environ.get("RTB_PROFESSIONAL_EVIDENCE_KEY") == "ab" * 32
    import hashlib

    from rtb.flow.verification import (
        verify_compile,
        verify_semantic,
        verify_smoke,
        verify_static,
        with_target_owned_magic,
    )
    from rtb.orchestrator.models import CandidateArtifacts
    from rtb.storage.campaigns import CandidateRepository
    from rtb.strategy_library.materialization import StrategyReuseMagicAuthority
    from tests import test_mcp_strategy_library as library
    from tests import test_strategy_library_materialization as materialization
    from tests import test_strategy_library_publication as publication

    env = qualified_env
    assert env.tmp_path.resolve() == case_root
    service = library._service(env.conn, case_root)
    for kind in ("compile", "static", "smoke", "semantic"):
        assert service.qualification_for_version(env.version_id).state_of(kind) == "passed"
    # Actual campaign row and fixed original clock, no MCP envelope or binding.
    materialized = materialization._service(env).materialize(
        materialization._materialization_request(env),
        campaign_row_id=env.campaign.id, now_utc=library._CLOCK,
    )
    assert materialized.design_id == library._TARGET_DESIGN_ID
    assert materialized.version_id == env.version_id
    assert library._source_path(env).read_bytes() == library._RETAINED_EMA_SOURCE.encode()
    assert library._blob_path(env, library._RETAINED_EMA_SOURCE).read_bytes() == (
        library._RETAINED_EMA_SOURCE.encode()
    )
    authority = StrategyReuseMagicAuthority(env.conn)
    magic_number = authority(library._TARGET_DESIGN_ID)
    assert magic_number is not None
    assert magic_number == materialized.target_magic_number
    verification_inputs = {}
    smoke_subjects = []

    def target_inputs(inputs):
        # The unchanged flow helper implements the same input overlay as the
        # former adapter; its authority is the actual materialized target row.
        assert authority(library._TARGET_DESIGN_ID) == magic_number
        effective = with_target_owned_magic(inputs, magic_number)
        assert effective["InpMagicNumber"] == materialized.target_magic_number
        return effective

    def smoke_fn(ex5_path, inputs):
        effective = target_inputs(inputs)
        verification_inputs["smoke"] = dict(effective)
        row = env.conn.execute(
            "SELECT subject_source_sha256, subject_ex5_sha256 FROM "
            "strategy_library_native_smoke_receipts WHERE design_id=? "
            "AND phase='claimed' ORDER BY id DESC LIMIT 1", (library._TARGET_DESIGN_ID,),
        ).fetchone()
        assert row is not None, "native smoke must claim before the external seam"
        subject = (hashlib.sha256(ex5_path.with_suffix(".mq5").read_bytes()).hexdigest(),
                   hashlib.sha256(ex5_path.read_bytes()).hexdigest())
        assert tuple(row) == subject
        smoke_subjects.append(subject)
        return publication._default_smoke_fn(ex5_path, effective)

    def diagnostic_fn(ex5_path, inputs):
        effective = target_inputs(inputs)
        verification_inputs["semantic"] = dict(effective)
        return library._default_diagnostic_fn(ex5_path, effective)

    workspace = library._publication_workspace_root(case_root)
    verification_workspace = library.VerificationWorkspace(
        conn=env.conn, workspace_root=workspace, kernel_root=library.DEFAULT_KERNEL_ROOT,
    )
    deps = library.VerificationDeps(
        compile_fn=_profile_reuse_resume_synthetic_compile_fn, smoke_fn=smoke_fn,
        diagnostic_backtest_fn=diagnostic_fn,
    )
    def smoke_sink(request):
        return service.record_native_smoke_evidence(
            request, now_utc=library._CLOCK,
        )

    static = verify_static(verification_workspace, design_id=library._TARGET_DESIGN_ID)
    assert static["passed"] is True, static
    compiled = verify_compile(verification_workspace, deps, design_id=library._TARGET_DESIGN_ID)
    assert compiled["status"] == "ok", compiled
    smoke = verify_smoke(verification_workspace, deps, design_id=library._TARGET_DESIGN_ID,
                         evidence_sink=smoke_sink)
    assert smoke["passed"] is True, smoke
    semantic = verify_semantic(verification_workspace, deps, design_id=library._TARGET_DESIGN_ID)
    assert semantic["outcome"] == "VERIFIED", semantic
    assert (workspace / library._TARGET_DESIGN_ID / ".rtb-verification" /
            "compile-receipt.json").is_file()
    minted = library.freeze_and_mint(
        verification_workspace, deps, design_id=library._TARGET_DESIGN_ID,
        campaign_id=library._PREVIEW_CAMPAIGN_ID,
        candidate_id=library._MATERIALIZED_CANDIDATE,
        generation=1, complexity_score=1.0, now_utc=library._CLOCK,
        usage_fn=library._usage_fn,
        publication_sink=service.mint_publication_sink(metadata=library._METADATA),
    )
    assert minted["status"] == "minted", minted
    candidate = CandidateRepository(env.conn).get(library._MATERIALIZED_CANDIDATE)
    assert candidate is not None
    assert candidate.lineage_strategy_id == library._TARGET_STRATEGY_ID
    # Mint can instrument/recompile. Persist a fresh native smoke for that
    # actual subject before inspecting retained provenance/qualification.
    smoke = verify_smoke(verification_workspace, deps, design_id=library._TARGET_DESIGN_ID,
                         evidence_sink=smoke_sink)
    assert smoke["passed"] is True, smoke
    link = env.conn.execute(
        "SELECT design_id, candidate_id, version_id, effective_inputs_json "
        "FROM strategy_library_evaluation_links WHERE candidate_id=?", (candidate.id,),
    ).fetchone()
    assert link is not None
    assert tuple(link[:3]) == (library._TARGET_DESIGN_ID, candidate.id, env.version_id)
    effective_inputs = json.loads(link[3])
    requested = {k: v for k, v in effective_inputs.items() if k != "InpDiagnosticMode"}
    assert set(verification_inputs) == {"smoke", "semantic"}
    for inputs in verification_inputs.values():
        assert {k: v for k, v in inputs.items() if k != "InpDiagnosticMode"} == requested
    provenance = service.resolve_provenance(
        design_id=library._TARGET_DESIGN_ID, campaign_id=library._PREVIEW_CAMPAIGN_ID,
        candidate_id=library._MATERIALIZED_CANDIDATE,
    )
    assert smoke_subjects[-1] == (
        provenance.instrumented_source_sha256, provenance.ex5_sha256)
    attestation = publication.StrategyLibraryPublicationRepository(
        env.conn).native_semantic_attestation(
            provenance.provenance_sha256,
        )
    assert attestation is not None
    assert (attestation.design_id, attestation.campaign_id, attestation.candidate_id) == (
        library._TARGET_DESIGN_ID, library._PREVIEW_CAMPAIGN_ID, library._MATERIALIZED_CANDIDATE,
    )
    assert attestation.attestation_sha256 == hashlib.sha256(
        attestation.attestation_json.encode()).hexdigest()
    # Read selected native generation authority; never synthesize a digest row.
    from rtb.storage.generation_attempts import GenerationAttemptRepository
    repository = GenerationAttemptRepository(env.conn)
    target_selected = repository.selected(library._MATERIALIZED_CANDIDATE)
    upstream_selected = repository.selected("20261012-eurusd-h1-r1-upstream-001")
    target_ex5 = library._source_path(env).with_suffix(".ex5")
    # Locate the native upstream translation unit within its own design only.
    upstream_sources = list(
        (workspace / upstream_selected.attempt.design_id / "Experts").glob("*.mq5"))
    assert len(upstream_sources) == 1
    upstream_ex5 = upstream_sources[0].with_suffix(".ex5")
    target_digest = hashlib.sha256(target_ex5.read_bytes()).hexdigest()
    upstream_digest = hashlib.sha256(upstream_ex5.read_bytes()).hexdigest()
    assert repository.code_sha256(target_selected.attempt_id) == target_digest
    assert repository.code_sha256(upstream_selected.attempt_id) == upstream_digest
    upstream_provenance = service.resolve_provenance(
        design_id=upstream_selected.attempt.design_id,
        campaign_id=env.campaign.campaign_id,
        candidate_id="20261012-eurusd-h1-r1-upstream-001",
    )
    assert upstream_provenance.ex5_sha256 == upstream_digest
    assert provenance.ex5_sha256 == target_digest
    assert upstream_digest != target_digest
    assert upstream_provenance.instrumented_source_sha256 != provenance.instrumented_source_sha256
    assert hashlib.sha256(upstream_sources[0].read_bytes()).hexdigest() == (
        upstream_provenance.instrumented_source_sha256)
    assert hashlib.sha256(library._source_path(env).read_bytes()).hexdigest() == (
        provenance.instrumented_source_sha256)
    artifacts = CandidateArtifacts(
        ex5_path=library._source_path(env).with_suffix(".ex5"),
        mq5_path=library._source_path(env), symbol="EURUSD", period="H1",
        code_sha256=provenance.instrumented_source_sha256,
        design_id=library._TARGET_DESIGN_ID,
    )
    return {
        "env": env, "candidate": candidate, "design_id": library._TARGET_DESIGN_ID,
        "provenance": provenance, "artifacts": artifacts,
        "effective_inputs": effective_inputs, "verification_inputs": verification_inputs,
        "workspace_root": workspace,
        "upstream_mq5_path": upstream_sources[0],
        "upstream_ex5_path": upstream_ex5,
    }

class _profile_reuse_resume_R1ExternalBoundaryReached(Exception):
    """Intentional halt before any external Model1 execution or receipt exists."""

def _profile_reuse_resume_prepare_native_profile_plan(target_fixture, *, config, approved, now_fn):
    """Persist a native automatic-profile plan, stopping at its first Model1 seam.

    The caller supplies its operator-selected AutomaticProfileConfig and approved
    target, and keeps the original MonkeyPatch.context() alive throughout. This
    helper neither qualifies upstream evidence nor drives candidate transitions.
    Returned deps retain the halted boundary; they are not resume dependencies.
    """
    import os

    env = target_fixture["env"]
    assert Path(os.environ["LOCALAPPDATA"]).resolve() == env.tmp_path.resolve() / "localappdata"
    assert os.environ.get("RTB_PROFESSIONAL_EVIDENCE_KEY") == "ab" * 32
    import hashlib

    from rtb.fidelity import ExecutionFidelityPolicy
    from rtb.flow.models import StrategyDesign
    from rtb.optimization.profile_config import AutomaticProfileConfig
    from rtb.optimization.profile_plan import validate_profile_document
    from rtb.orchestrator import driver
    from rtb.orchestrator.models import TesterDeps
    from rtb.orchestrator.producers import build_optimization_producer
    from rtb.storage.campaigns import ExecutionProfileRepository
    from rtb.storage.evidence import StagedOptimizationRepository
    from rtb.storage.ingest import StrategyBinding
    from rtb.storage.strategy_designs import StrategyDesignRepository
    from rtb.strategy_library.materialization import StrategyReuseMagicAuthority

    assert isinstance(config, AutomaticProfileConfig)
    candidate = target_fixture["candidate"]
    artifacts = target_fixture["artifacts"]
    conn = env.conn
    repository = StagedOptimizationRepository(conn)
    assert repository.get_plan(candidate.id) is None, "never preseed or replace a plan"
    assert candidate.campaign_id == env.campaign.id
    assert candidate.lineage_strategy_id == config.strategy_id
    fidelity = ExecutionFidelityPolicy()
    assert config.promotion_shortlist_k == fidelity.shortlist_size
    design_record = StrategyDesignRepository(conn).get_by_candidate(
        candidate_row_id=candidate.id,
    )
    assert design_record is not None and design_record.design_id == target_fixture["design_id"]
    design = StrategyDesign.model_validate_json(design_record.design_json)
    declared_names = frozenset(parameter.name for parameter in design.parameters)
    assert all(item.name in declared_names for item in config.eligible_parameters)
    authority = StrategyReuseMagicAuthority(conn)
    native_binding = authority.dispatch_binding(
        design_id=design_record.design_id, campaign_row_id=candidate.campaign_id,
    )
    assert native_binding is not None
    binding = StrategyBinding(
        strategy_id=native_binding.strategy_id, version=native_binding.version,
        magic_number=native_binding.magic_number, symbol=native_binding.symbol,
        timeframe=native_binding.timeframe,
    )

    def verify_source(ex5_path):
        driver._verify_reused_target_source(
            conn, candidate=candidate, workspace_root=target_fixture["workspace_root"],
            staged_ex5_path=Path(ex5_path),
        )

    verify_source(artifacts.ex5_path)
    magic = driver._reused_target_magic(
        conn, artifacts=artifacts, candidate=candidate, binding=binding,
    )
    assert magic is not None
    linked_inputs = authority.dispatch_effective_inputs(
        design_id=design_record.design_id, campaign_row_id=candidate.campaign_id,
        candidate_id=candidate.candidate_id,
    )
    assert linked_inputs is not None and dict(linked_inputs) == target_fixture["effective_inputs"]
    parameters = json.loads(candidate.params_json)
    for item in config.eligible_parameters:
        assert type(parameters[item.name]) is type(item.baseline)
        assert parameters[item.name] == item.baseline == linked_inputs[item.name]
    projection = ExecutionProfileRepository(conn).project_for_campaign(env.campaign.id)
    profile = ExecutionProfileRepository(conn).runtime_projection(
        projection.profile_id).runtime_profile
    assert profile.model == 4, "retain the actual bound decisive profile"
    reached = []

    class PlanOnlyBoundary:
        def execute_exploratory(self, **kwargs):
            saved = repository.get_plan(candidate.id)
            assert saved is not None, "native producer must persist before external execution"
            assert hashlib.sha256(saved.plan_json.encode()).hexdigest() == saved.plan_sha256
            dispatch = kwargs["dispatch"]
            assert dispatch.stage == "SCREENING_MODEL1_M1_OHLC"
            assert fidelity.exploration_model == 1
            assert kwargs["professional_profile"] == profile
            assert kwargs["candidate"].id == candidate.id
            assert kwargs["parameters"]["InpMagicNumber"] == magic.magic_number
            assert all(row.stage == "SCREENING_MODEL1_M1_OHLC"
                       for row in repository.list_dispatches(candidate.id)), "no Model4 dispatch"
            document = json.loads(saved.plan_json)
            assert document["candidate_id"] == candidate.id
            assert document["selection_only"] is True
            assert document["schema_version"] == 3
            assert all(json.loads(point)["InpMagicNumber"] == magic.magic_number
                       for point in document["points"])
            reached.append(dispatch)
            raise _profile_reuse_resume_R1ExternalBoundaryReached()

        def __getattr__(self, name):
            raise AssertionError(f"unsupported external operation: {name}")

    boundary = PlanOnlyBoundary()
    deps = driver._target_owned_dispatch_deps(
        TesterDeps(optimization_fn=build_optimization_producer(boundary)),
        magic_number=magic.magic_number, effective_inputs=linked_inputs,
        declared_parameter_names=declared_names, verify_dispatch_fn=verify_source,
    )
    try:
        deps.optimization_fn(
            conn=conn, approved=approved, campaign=env.campaign, candidate=candidate,
            artifacts=artifacts, parameters=parameters, config=config,
            execution_fidelity=fidelity, now_fn=now_fn,
        )
    except _profile_reuse_resume_R1ExternalBoundaryReached:
        assert len(reached) == 1
    else:
        raise AssertionError("native producer did not reach the deliberate external halt")
    saved = repository.get_plan(candidate.id)
    assert saved is not None
    assert repository.outcome(reached[0].dispatch_id) is None
    assert driver._reused_target_magic(
        conn, artifacts=artifacts, candidate=candidate, binding=binding,
    ) == magic
    assert hashlib.sha256(saved.plan_json.encode()).hexdigest() == saved.plan_sha256
    persisted_profile = validate_profile_document(json.loads(saved.plan_json))
    assert persisted_profile is not None
    persisted_baseline = persisted_profile.envelope()['baseline']
    return {
        "persisted_baseline": persisted_baseline, "persisted_profile": persisted_profile,
        **target_fixture, "plan": saved, "dispatch": reached[0], "config": config,
        "execution_fidelity": fidelity, "target_magic": magic, "binding": binding,
        "parameters": parameters, "deps": deps, "boundary": boundary,
        "external_calls": reached,
    }

def _profile_reuse_resume_prepare_native_resume_case(tmp_path, monkeypatch):
    """Source-only prepared case; caller owns isolation and the entire patch lifetime.

    capture is a callable receiving one JSON-compatible result. Setup/authentication
    errors deliberately escape; only the frozen-identity refusal is evidence.
    No candidate state, native function, profile, plan, or outcome is patched.
    """
    from rtb.flow.models import StrategyDesign
    from rtb.optimization.profile_config import (
        AutomaticProfileConfig,
        EligibleParameter,
        PercentAxis,
    )
    from rtb.storage.evidence import StagedOptimizationRepository
    from rtb.storage.strategy_designs import StrategyDesignRepository
    from rtb.tester.guard import ApprovedTarget
    from tests import test_mcp_strategy_library as library

    upstream = _profile_reuse_resume_prepare_native_upstream(tmp_path, monkeypatch=monkeypatch)
    target = _profile_reuse_resume_prepare_materialized_mint(
        tmp_path, qualified_env=upstream, fake_mt5=None)
    env, candidate = target['env'], target['candidate']
    record = StrategyDesignRepository(env.conn).get_by_candidate(candidate.id)
    assert record is not None
    design = StrategyDesign.model_validate_json(record.design_json)
    params = json.loads(candidate.params_json)
    eligible = tuple(EligibleParameter(
        name=p.name, numeric_type='int' if type(params[p.name]) is int else 'real',
        baseline=params[p.name], min_value=p.minimum, max_value=p.maximum,
    ) for p in design.parameters if p.optimizable and p.name != 'InpMagicNumber')
    assert eligible, 'genuine target must declare a non-Magic optimizable parameter'
    config = AutomaticProfileConfig(
        axes=tuple(PercentAxis(name=p.name, requested_levels=3) for p in eligible),
        eligible_parameters=eligible, strategy_id=candidate.lineage_strategy_id,
        strategy_revision='r1-unchanged-resume', max_grid_points=3,
        promotion_shortlist_k=2,
    )
    terminal = library._terminal_config(library.Mode.RESEARCH, 'research_library_materialize_mint')
    approved = ApprovedTarget(terminal, research_prefix='C:/MT5')
    def now_fn():
        return library._CLOCK

    prepared = _profile_reuse_resume_prepare_native_profile_plan(
        target, config=config, approved=approved, now_fn=now_fn)
    repository = StagedOptimizationRepository(env.conn)
    original = prepared['plan']
    original_source = target['artifacts'].mq5_path.read_bytes()
    return locals()

@pytest.fixture
def _profile_reuse_resume_case(tmp_path, monkeypatch):
    """Keep environment ownership alive through setup, native readback and controls."""
    with monkeypatch.context() as owned:
        owned.setenv('RTB_PROFESSIONAL_EVIDENCE_KEY', 'ab' * 32)
        for name, directory in (('APPDATA', 'appdata'), ('TEMP', 'temp'), ('TMP', 'temp')):
            path = tmp_path / directory
            path.mkdir(exist_ok=True)
            owned.setenv(name, str(path))
        context = _profile_reuse_resume_prepare_native_resume_case(tmp_path, owned)
        try:
            yield context
        finally:
            context['env'].conn.close()


def _profile_reuse_resume_configs(context):
    from rtb.orchestrator.models import PipelineConfigs, SmokeConfig
    from rtb.robustness.config import MonteCarloConfig
    from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
    from rtb.walkforward.config import WalkForwardConfig

    eligible = context['eligible'][0]
    return PipelineConfigs(
        walk_forward=WalkForwardConfig(n_folds=2, min_fold_days=1),
        sensitivity=SensitivityConfig(perturbations=(ParameterPerturbation(
            name=eligible.name, step=1 if eligible.numeric_type == 'int' else 0.01,
            n_steps=1,
        ),)), monte_carlo=MonteCarloConfig(), optimization=context['config'],
        smoke=SmokeConfig(window_days=30),
        execution_fidelity=context['prepared']['execution_fidelity'],
    )


def _profile_reuse_resume_authenticate(context):
    import hashlib

    from rtb.optimization.profile_plan import validate_profile_document
    from rtb.orchestrator import driver

    target, prepared = context['target'], context['prepared']
    conn, candidate = context['env'].conn, context['candidate']
    before = conn.total_changes
    driver._verify_reused_target_source(
        conn, candidate=candidate, workspace_root=target['workspace_root'],
        staged_ex5_path=target['artifacts'].ex5_path,
    )
    assert driver._reused_target_magic(
        conn, artifacts=target['artifacts'], candidate=candidate,
        binding=prepared['binding'],
    ) == prepared['target_magic']
    saved = context['repository'].get_plan(candidate.id)
    assert saved == context['original']
    assert hashlib.sha256(saved.plan_json.encode()).hexdigest() == saved.plan_sha256
    assert validate_profile_document(json.loads(saved.plan_json)) == prepared['persisted_profile']
    assert conn.total_changes == before
    return saved


def test_profile_reuse_resume_unchanged_native_authority(_profile_reuse_resume_case):
    """Future correction accepts unchanged authority in preflight and direct driver."""
    from dataclasses import replace

    from rtb.campaign.limits import CampaignUsage
    from rtb.orchestrator import driver
    from rtb.orchestrator.preflight import _resolve_effective_params

    context = _profile_reuse_resume_case
    conn, candidate = context['env'].conn, context['candidate']
    prepared, target = context['prepared'], context['target']
    original = _profile_reuse_resume_authenticate(context)
    configs = _profile_reuse_resume_configs(context)
    params = _resolve_effective_params(conn, candidate)
    assert params == context['params']
    changes = conn.total_changes
    # Do not catch current identity mismatch: it is the intended future RED.
    verify_robustness_config_usable(conn, candidate=candidate, configs=configs)
    assert conn.total_changes == changes
    assert context['repository'].get_plan(candidate.id) == original

    def forbidden_external(*args, **kwargs):
        raise AssertionError('unexpected external tester callback')

    deps = replace(prepared['deps'], run_backtest_fn=forbidden_external,
                   parse_report_fn=forbidden_external, compile_ea_fn=forbidden_external)
    usage = CampaignUsage(candidate_count=1, generation=candidate.generation,
                          optimization_passes=0, elapsed_runtime_seconds=0.0,
                          parameter_count=len(context['design'].parameters), complexity_score=1.0)
    from pathlib import Path

    from rtb.orchestrator import producers, staged_optimization
    from rtb.storage.evidence import StagedAttemptAdmissionKind

    repository = context['repository']
    dispatches = tuple(repository.list_dispatches(candidate.id))
    assert len(dispatches) == 1
    dispatch = dispatches[0]
    changes = conn.total_changes
    selection = staged_optimization.resolve_staged_attempt(
        repository, candidate_id=candidate.id,
        stage=dispatch.stage, ordinal=dispatch.point_ordinal,
    )
    assert selection.dispatch == dispatch
    assert selection.outcome is None
    assert selection.claimed_uncommitted is True
    assert selection.recovered_predecessors == ()
    assert selection.admission is StagedAttemptAdmissionKind.INCOMPLETE_CLAIMED
    assert conn.total_changes == changes
    before = len(prepared['external_calls'])
    # The fixture intentionally halted after claim, before committing an outcome.
    # Correct identity admits the native producer, not replay of uncertain work.
    with pytest.raises(staged_optimization.StagedOptimizationBlocked) as caught:
        driver._step_backtested(
            conn, approved=context['approved'], campaign=context['env'].campaign,
            candidate=candidate, params=params, artifacts=target['artifacts'],
            configs=configs, usage=usage, now_fn=context['now_fn'], deps=deps,
        )
    assert str(caught.value) == 'incomplete claimed attempt requires audited recovery'
    frames = []
    traceback = caught.value.__traceback__
    while traceback is not None:
        code = traceback.tb_frame.f_code
        frames.append((Path(code.co_filename).resolve(), code.co_qualname,
                       traceback.tb_lineno))
        traceback = traceback.tb_next
    assert any(path == Path(producers.__file__).resolve()
               and name == 'build_optimization_producer.<locals>.produce'
               for path, name, _ in frames)
    assert (Path(staged_optimization.__file__).resolve(), '_execute_point', 134) in frames
    assert len(prepared['external_calls']) == before
    assert tuple(repository.list_dispatches(candidate.id)) == dispatches
    assert staged_optimization.resolve_staged_attempt(
        repository, candidate_id=candidate.id,
        stage=dispatch.stage, ordinal=dispatch.point_ordinal,
    ) == selection
    assert conn.total_changes == changes
    assert _profile_reuse_resume_authenticate(context) == original
    assert target['artifacts'].mq5_path.read_bytes() == context['original_source']
    assert all(context['repository'].outcome(row.dispatch_id) is None
               for row in context['repository'].list_dispatches(candidate.id))


@pytest.mark.parametrize('change', ('budget', 'input'))
def test_profile_reuse_resume_changed_identity_refused(_profile_reuse_resume_case, change):
    """Native frozen validator refuses changed controls without another external call."""
    from dataclasses import replace

    from rtb.optimization.profile_plan import frozen_profile_plan

    context = _profile_reuse_resume_case
    original = _profile_reuse_resume_authenticate(context)
    prepared = context['prepared']
    baseline = dict(prepared['persisted_baseline'])
    config = context['config']
    if change == 'budget':
        config = replace(config, max_grid_points=config.max_grid_points + 1)
    else:
        from rtb.strategy_library.materialization import StrategyReuseMagicAuthority

        linked = StrategyReuseMagicAuthority(context['env'].conn).dispatch_effective_inputs(
            design_id=context['target']['design_id'],
            campaign_row_id=context['candidate'].campaign_id,
            candidate_id=context['candidate'].candidate_id,
        )
        assert linked is not None
        assert baseline['FastPeriod'] == linked['FastPeriod']
        baseline['FastPeriod'] += 1
        config = replace(config, eligible_parameters=tuple(
            replace(item, baseline=baseline['FastPeriod']) if item.name == 'FastPeriod' else item
            for item in config.eligible_parameters
        ))
        assert baseline['FastPeriod'] != linked['FastPeriod']
    changes = context['env'].conn.total_changes
    dispatches = context['repository'].list_dispatches(context['candidate'].id)
    with pytest.raises(ValueError, match='^automatic profile resume identity differs$'):
        frozen_profile_plan(context['repository'], context['candidate'].id, baseline, config)
    assert context['env'].conn.total_changes == changes
    assert len(prepared['external_calls']) == 1
    assert context['repository'].list_dispatches(context['candidate'].id) == dispatches
    assert _profile_reuse_resume_authenticate(context) == original


@pytest.mark.parametrize('change', ('source', 'evaluation_link', 'design_label', 'compile_receipt'))
def test_profile_reuse_resume_native_authority_tamper_refused(_profile_reuse_resume_case, change):
    """Fail closed on actual source bytes or substituted candidate/design subjects."""
    from dataclasses import replace

    from rtb.orchestrator import driver

    context = _profile_reuse_resume_case
    original = _profile_reuse_resume_authenticate(context)
    conn, candidate = context['env'].conn, context['candidate']
    prepared, target = context['prepared'], context['target']
    changes = conn.total_changes
    dispatches = context['repository'].list_dispatches(candidate.id)
    artifacts = target['artifacts']
    if change == 'source':
        path = artifacts.mq5_path
        tampered = context['original_source'] + b'\n// isolated R1 source-tamper control\n'
        path.write_bytes(tampered)

        def call():
            return driver._verify_reused_target_source(
                conn, candidate=candidate, workspace_root=target['workspace_root'],
                staged_ex5_path=artifacts.ex5_path,
            )

    elif change == 'compile_receipt':
        path = (target['workspace_root'] / target['design_id']
                / '.rtb-verification' / 'compile-receipt.json')
        receipt = json.loads(path.read_bytes())
        assert receipt['source_sha256'] != '0' * 64
        receipt['source_sha256'] = '0' * 64
        tampered = json.dumps(receipt, sort_keys=True).encode('utf-8')
        path.write_bytes(tampered)

        def call():
            return driver._verify_reused_target_source(
                conn, candidate=candidate, workspace_root=target['workspace_root'],
                staged_ex5_path=artifacts.ex5_path,
            )

    elif change == 'evaluation_link':
        substituted = replace(candidate, candidate_id='20261012-eurusd-h1-unlinked-001')

        def call():
            return driver._reused_target_magic(
                conn, artifacts=artifacts, candidate=substituted, binding=prepared['binding'],
            )
    else:
        substituted = replace(artifacts, design_id='20261012-eurusd-h1-substituted-001')

        def call():
            return driver._reused_target_magic(
                conn, artifacts=substituted, candidate=candidate, binding=prepared['binding'],
            )
    with pytest.raises(InputBindingError) as refusal:
        call()
    if change in ('source', 'compile_receipt'):
        from rtb.strategy_library.service import ProvenanceMismatchError

        assert isinstance(refusal.value.__cause__, ProvenanceMismatchError)
        assert path.read_bytes() == tampered  # Failed bytes are never restored.
    assert conn.total_changes == changes
    assert context['repository'].get_plan(candidate.id) == original
    assert context['repository'].list_dispatches(candidate.id) == dispatches
    assert len(prepared['external_calls']) == 1


@pytest.mark.parametrize('change', ('magic', 'evaluation_link'))
def test_profile_reuse_preflight_maps_authenticated_refusal(_profile_reuse_resume_case, change):
    """Valid native reuse passes; invalid authority reaches the typed preflight boundary."""
    from dataclasses import replace

    from rtb.orchestrator.preflight import auto_profile_baseline_parameters

    context = _profile_reuse_resume_case
    conn, candidate = context['env'].conn, context['candidate']
    configs = _profile_reuse_resume_configs(context)
    original = _profile_reuse_resume_authenticate(context)
    before = conn.total_changes
    dispatches = tuple(context['repository'].list_dispatches(candidate.id))
    calls = len(context['prepared']['external_calls'])
    verify_robustness_config_usable(conn, candidate=candidate, configs=configs)
    if change == 'magic':
        parameters = json.loads(candidate.params_json)
        parameters['InpMagicNumber'] = context['prepared']['target_magic'].magic_number + 1
        invalid = replace(candidate, params_json=json.dumps(parameters))
    else:
        invalid = replace(candidate, candidate_id='20261012-eurusd-h1-unlinked-001')
    # Establish genuine authentication refusal, not an injected arbitrary exception.
    with pytest.raises(InputBindingError):
        auto_profile_baseline_parameters(conn, invalid)
    with pytest.raises(UnusableRobustnessConfigError) as refused:
        verify_robustness_config_usable(conn, candidate=invalid, configs=configs)
    assert isinstance(refused.value.__cause__, InputBindingError)
    assert conn.total_changes == before
    assert context['repository'].get_plan(candidate.id) == original
    assert tuple(context['repository'].list_dispatches(candidate.id)) == dispatches
    assert len(context['prepared']['external_calls']) == calls


def test_profile_reuse_resume_ordinary_baseline_unchanged(_profile_reuse_resume_case):
    """Native upstream candidate has no reuse link: its declared baseline stays intact."""
    from dataclasses import replace

    from rtb.optimization.profile_plan import build_profile_plan
    from rtb.orchestrator.preflight import _resolve_effective_params
    from rtb.storage.campaigns import CandidateRepository

    context = _profile_reuse_resume_case
    conn = context['env'].conn
    candidate = CandidateRepository(conn).get('20261012-eurusd-h1-r1-upstream-001')
    assert candidate is not None
    assert conn.execute(
        'SELECT 1 FROM strategy_library_evaluation_links WHERE candidate_id=?',
        (candidate.id,),
    ).fetchone() is None
    changes = conn.total_changes
    parameters = json.loads(candidate.params_json)
    assert _resolve_effective_params(conn, candidate) == parameters
    config = replace(context['config'], strategy_id=candidate.lineage_strategy_id)
    identity = build_profile_plan(parameters, config)
    assert identity.envelope()['baseline'] == parameters
    assert conn.total_changes == changes
    _assert_profile_reuse_resume_ordinary_native_preflight_is_read_only(
        context['tmp_path'] / 'ordinary-preflight',
    )


def _assert_profile_reuse_resume_ordinary_native_preflight_is_read_only(tmp_path):
    """Ordinary setup is independent of the target-bound reuse dependencies."""
    from rtb.orchestrator.preflight import (
        _resolve_effective_params,
        auto_profile_baseline_parameters,
    )
    from rtb.storage.db import connect
    from tests.test_orchestrator_driver import _configs

    tmp_path.mkdir()
    conn = connect(tmp_path / 'ordinary.db')
    try:
        campaign = _make_campaign(conn, campaign_id="ordinary-preflight")
        strategy = StrategyRepository(conn).register(
            strategy_id="ordinary-preflight", version=1, magic_number=_MAGIC,
            symbol=_SYMBOL, timeframe=_TIMEFRAME, created_at_utc=_NOW,
        )
        candidate = _make_unlinked_candidate(
            conn, campaign=campaign, candidate_id="ordinary-preflight",
            strategy=strategy,
        )
        ordinary_configs = _configs()
        before = conn.total_changes
        baseline = _resolve_effective_params(conn, candidate)
        assert StrategyDesignRepository(conn).get_by_candidate(candidate.id) is None
        assert auto_profile_baseline_parameters(conn, candidate) == baseline
        verify_robustness_config_usable(
            conn, candidate=candidate, configs=ordinary_configs,
        )
        assert _resolve_effective_params(conn, candidate) == baseline
        assert conn.total_changes == before
    finally:
        conn.close()
