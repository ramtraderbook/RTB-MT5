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
