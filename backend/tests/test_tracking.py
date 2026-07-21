"""Unit + hygiene tests for `rtb.tracking` (Phase 8c, change
`phase-8c-mlflow-tracking`).

Standard mode (strict TDD disabled, per `sdd/rtb-mt5/testing-capabilities`
#2833). Every test that touches an MLflow store passes an explicit
`tmp_path`-derived `tracking_root` -- the module-scoped autouse guard at
the bottom of this file proves neither a real `./mlruns` nor
`backend/var/mlruns` is ever created by running this file."""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import mlflow.artifacts
import pytest
from mlflow.tracking import MlflowClient

from rtb.robustness.models import MonteCarloResult
from rtb.storage.campaigns import (
    Campaign,
    Candidate,
    MonteCarloResultRecord,
    OOSResult,
    SensitivityResultRecord,
    WalkForwardResultRecord,
)
from rtb.storage.repositories import Strategy
from rtb.tracking import logger, translate
from rtb.tracking.store import DEFAULT_TRACKING_ROOT, tracking_uri

_TRACKING_SRC = Path(__file__).resolve().parents[2] / "backend" / "src" / "rtb" / "tracking"

_ALLOWED_RTB_PREFIXES = (
    "rtb.storage.campaigns",
    "rtb.storage.repositories",
    "rtb.campaign.manifest",
    "rtb.robustness.models",
    "rtb.tracking",
)


# --- Fixture builders (frozen, JSON-serializable records -- no DB
# needed, `translate.py` never touches a connection). ---------------


def _fixture_strategy() -> Strategy:
    return Strategy(
        id=1,
        strategy_id="strat_track",
        version=1,
        magic_number=910001,
        symbol="EURUSD",
        timeframe="M15",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _fixture_campaign() -> Campaign:
    return Campaign(
        id=1,
        campaign_id="camp_track",
        spec_json="{}",
        limits_json="{}",
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        state="ACTIVE",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _fixture_candidate() -> Candidate:
    return Candidate(
        id=1,
        campaign_id=1,
        candidate_id="cand_track",
        state="MONTE_CARLO_PASSED",
        params_json='{"period": 14}',
        lineage_strategy_id="strat_track",
        generation=1,
        optimization_passes=2,
        parameter_count=5,
        complexity_score=1.2345,
        created_at_utc="2020-01-02T00:00:00Z",
    )


def _fixture_oos() -> OOSResult:
    return OOSResult(
        id=1,
        campaign_id=1,
        candidate_id=1,
        backtest_id=None,
        passed=True,
        metrics_json='{"net_profit": 100.0}',
        recorded_at_utc="2020-02-06T00:00:00Z",
    )


def _fixture_walk_forward() -> WalkForwardResultRecord:
    return WalkForwardResultRecord(
        id=1,
        candidate_id=1,
        fold_windows_json='[{"index": 0}]',
        fold_metrics_json='[{"net_profit": 100.0}]',
        profitable_fold_fraction=0.8,
        max_fold_profit_share=0.3,
        passed=True,
        recorded_at_utc="2020-02-07T00:00:01Z",
    )


def _fixture_sensitivity() -> SensitivityResultRecord:
    return SensitivityResultRecord(
        id=1,
        candidate_id=1,
        base_params_json='{"period": 14}',
        grid_points_json='[{"index": 0}]',
        grid_metrics_json='[{"net_profit": 100.0}]',
        robust_point_fraction=1.0,
        baseline_net_profit=100.0,
        evaluation_from_utc="2020-01-01",
        evaluation_to_utc="2020-05-31",
        passed=True,
        recorded_at_utc="2020-02-07T00:00:02Z",
    )


def _fixture_monte_carlo() -> MonteCarloResultRecord:
    result = MonteCarloResult(
        n_simulations=500,
        seed=20260720,
        methods=("bootstrap",),
        starting_balance=10000.0,
        dd_p50=50.0,
        dd_p80=80.0,
        dd_p90=90.0,
        dd_p95=95.0,
        profit_p10=10.0,
        profit_p50=50.0,
        profit_p90=90.0,
        losing_streak_p50=2.0,
        losing_streak_p90=4.0,
        losing_streak_max=5,
        risk_of_ruin=0.01,
        expectancy_ci_low=1.0,
        expectancy_ci_mid=2.0,
        expectancy_ci_high=3.0,
        prob_end_negative=0.1,
    )
    return MonteCarloResultRecord(
        id=1,
        candidate_id=1,
        backtest_id=None,
        passed=True,
        real_max_drawdown=89.0,
        result_json=result.to_json(),
        recorded_at_utc="2020-02-07T00:00:03Z",
    )


class TestTrackingUri:
    """Task 2.1/2.2: `tracking_uri()` is a pure computation -- no
    `mlflow` import needed, no directory ever created."""

    def test_default_root_resolves_to_an_absolute_file_uri_ending_in_backend_var_mlruns(
        self,
    ) -> None:
        uri = tracking_uri(DEFAULT_TRACKING_ROOT)

        assert uri.startswith("file://")
        assert uri.replace("\\", "/").rstrip("/").endswith("backend/var/mlruns")
        assert not (Path.cwd() / "backend" / "var" / "mlruns").exists()


class TestRunParams:
    """Task 2.3/2.4: identity fields + candidate scalars, ints native,
    `complexity_score` via `repr()`."""

    def test_run_params_matches_fixture_values(self) -> None:
        strategy = _fixture_strategy()
        campaign = _fixture_campaign()
        candidate = _fixture_candidate()

        params = translate.run_params(strategy, campaign, candidate)

        assert params == {
            "strategy_id": "strat_track",
            "strategy_version": 1,
            "magic_number": 910001,
            "symbol": "EURUSD",
            "timeframe": "M15",
            "campaign_id": "camp_track",
            "candidate_id": "cand_track",
            "generation": 1,
            "optimization_passes": 2,
            "parameter_count": 5,
            "complexity_score": repr(1.2345),
        }
        assert isinstance(params["generation"], int)
        assert isinstance(params["complexity_score"], str)


class TestVerbatimArtifacts:
    """Task 2.5/2.6: every `*_json` column returned byte-identical to
    the fixture value, never re-serialized."""

    def test_verbatim_artifacts_are_byte_identical_to_inputs(self) -> None:
        oos = _fixture_oos()
        walk_forward = _fixture_walk_forward()
        sensitivity = _fixture_sensitivity()
        monte_carlo = _fixture_monte_carlo()

        artifacts = translate.verbatim_artifacts(
            oos=oos, walk_forward=walk_forward, sensitivity=sensitivity, monte_carlo=monte_carlo
        )

        assert artifacts["evidence/oos_metrics.json"] == oos.metrics_json
        assert artifacts["evidence/wf_fold_windows.json"] == walk_forward.fold_windows_json
        assert artifacts["evidence/wf_fold_metrics.json"] == walk_forward.fold_metrics_json
        assert (
            artifacts["evidence/sensitivity_base_params.json"] == sensitivity.base_params_json
        )
        assert artifacts["evidence/sensitivity_grid_points.json"] == sensitivity.grid_points_json
        assert (
            artifacts["evidence/sensitivity_grid_metrics.json"] == sensitivity.grid_metrics_json
        )
        assert artifacts["evidence/monte_carlo_result.json"] == monte_carlo.result_json


class TestNoInputMutation:
    """Task 2.7/2.8: no `translate.*` function mutates any input --
    snapshot equality before/after every call (frozen dataclasses make
    in-place mutation impossible, this proves no replacement/rebind
    happens either)."""

    def test_translate_functions_leave_inputs_unchanged(self) -> None:
        strategy = _fixture_strategy()
        campaign = _fixture_campaign()
        candidate = _fixture_candidate()
        oos = _fixture_oos()
        walk_forward = _fixture_walk_forward()
        sensitivity = _fixture_sensitivity()
        monte_carlo = _fixture_monte_carlo()

        before = (strategy, campaign, candidate, oos, walk_forward, sensitivity, monte_carlo)

        translate.run_params(strategy, campaign, candidate)
        translate.run_metrics(
            oos=oos, walk_forward=walk_forward, sensitivity=sensitivity, monte_carlo=monte_carlo
        )
        translate.run_tags(strategy=strategy, code_sha256="a" * 64, backtest_run_hash="b" * 64)
        translate.verbatim_artifacts(
            oos=oos, walk_forward=walk_forward, sensitivity=sensitivity, monte_carlo=monte_carlo
        )

        after = (strategy, campaign, candidate, oos, walk_forward, sensitivity, monte_carlo)
        assert before == after


class TestImportHygiene:
    """Task 2.9/2.10: static import allowlist for `rtb/tracking/*.py`
    (mirrors `test_permissions.py`'s regex-scan style) -- stdlib,
    `mlflow`, and the exact `rtb.*` prefixes named in the design are the
    only legal imports; no gate/machine/service/pipeline/mt5client
    import may ever appear. `translate.py` specifically imports no
    `mlflow` at all."""

    @staticmethod
    def _imported_module_names(py_file: Path) -> list[str]:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        names: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                names.append(node.module)
        return names

    def test_tracking_package_only_imports_the_allowlisted_modules(self) -> None:
        offending: list[str] = []
        for py_file in sorted(_TRACKING_SRC.glob("*.py")):
            for module_name in self._imported_module_names(py_file):
                if module_name == "mlflow" or module_name.startswith("mlflow."):
                    continue
                if any(
                    module_name == prefix or module_name.startswith(prefix + ".")
                    for prefix in _ALLOWED_RTB_PREFIXES
                ):
                    continue
                top_level = module_name.split(".")[0]
                if top_level in sys.stdlib_module_names:
                    continue
                offending.append(f"{py_file.name}: {module_name!r}")
        assert not offending, "\n".join(offending)

    def test_translate_module_imports_no_mlflow(self) -> None:
        module_names = self._imported_module_names(_TRACKING_SRC / "translate.py")
        assert not any(
            name == "mlflow" or name.startswith("mlflow.") for name in module_names
        )


class TestLogCandidateRun:
    """Task 3.1-3.4: logger + tmp store integration."""

    def test_logs_one_run_under_one_campaign_experiment_with_expected_tags(
        self, tmp_path: Path
    ) -> None:
        strategy = _fixture_strategy()
        campaign = _fixture_campaign()
        candidate = _fixture_candidate()
        oos = _fixture_oos()
        walk_forward = _fixture_walk_forward()
        sensitivity = _fixture_sensitivity()
        monte_carlo = _fixture_monte_carlo()

        run_id = logger.log_candidate_run(
            strategy=strategy,
            campaign=campaign,
            candidate=candidate,
            oos=oos,
            walk_forward=walk_forward,
            sensitivity=sensitivity,
            monte_carlo=monte_carlo,
            code_sha256="a" * 64,
            backtest_run_hash="b" * 64,
            tracking_root=tmp_path,
        )

        client = MlflowClient(tracking_uri=tracking_uri(tmp_path))
        experiment = client.get_experiment_by_name(campaign.campaign_id)
        assert experiment is not None
        runs = client.search_runs([experiment.experiment_id])
        assert len(runs) == 1

        run = runs[0]
        assert run.info.run_id == run_id
        assert run.info.run_name == candidate.candidate_id
        assert run.data.tags["rtb.strategy_id"] == strategy.strategy_id
        assert run.data.tags["rtb.run_hash"] == "b" * 64
        assert run.data.tags["rtb.code_sha256"] == "a" * 64
        assert run.data.params["candidate_id"] == candidate.candidate_id
        assert run.data.metrics["oos.passed"] == 1.0

    def test_logged_json_artifacts_are_byte_equal_to_inputs(self, tmp_path: Path) -> None:
        """Task 3.3/3.4: read-back byte-equality proves `mlflow.log_text`
        was used (never `mlflow.log_dict`, which would re-serialize)."""
        strategy = _fixture_strategy()
        campaign = _fixture_campaign()
        candidate = _fixture_candidate()
        oos = _fixture_oos()
        walk_forward = _fixture_walk_forward()
        sensitivity = _fixture_sensitivity()
        monte_carlo = _fixture_monte_carlo()

        run_id = logger.log_candidate_run(
            strategy=strategy,
            campaign=campaign,
            candidate=candidate,
            oos=oos,
            walk_forward=walk_forward,
            sensitivity=sensitivity,
            monte_carlo=monte_carlo,
            tracking_root=tmp_path,
        )

        expected = translate.verbatim_artifacts(
            oos=oos, walk_forward=walk_forward, sensitivity=sensitivity, monte_carlo=monte_carlo
        )
        uri = tracking_uri(tmp_path)
        for artifact_path, expected_text in expected.items():
            local_path = mlflow.artifacts.download_artifacts(
                run_id=run_id, artifact_path=artifact_path, tracking_uri=uri
            )
            actual_bytes = Path(local_path).read_bytes()
            assert actual_bytes == expected_text.encode("utf-8")

    def test_manifest_artifact_logged_only_when_code_sha256_given(self, tmp_path: Path) -> None:
        strategy = _fixture_strategy()
        campaign = _fixture_campaign()
        candidate = _fixture_candidate()
        oos = _fixture_oos()
        walk_forward = _fixture_walk_forward()
        sensitivity = _fixture_sensitivity()
        monte_carlo = _fixture_monte_carlo()

        run_id = logger.log_candidate_run(
            strategy=strategy,
            campaign=campaign,
            candidate=candidate,
            oos=oos,
            walk_forward=walk_forward,
            sensitivity=sensitivity,
            monte_carlo=monte_carlo,
            code_sha256="c" * 64,
            tracking_root=tmp_path,
        )

        uri = tracking_uri(tmp_path)
        local_path = mlflow.artifacts.download_artifacts(
            run_id=run_id, artifact_path="manifest.json", tracking_uri=uri
        )
        manifest = json.loads(Path(local_path).read_text(encoding="utf-8"))
        assert manifest["code_sha256"] == "c" * 64
        assert manifest["candidate"]["candidate_id"] == candidate.candidate_id


# --- Task 3.5/3.6: cwd guard -- module-scoped so it wraps every test in
# this file, proving none of them ever created a real store outside its
# own `tmp_path`. -----------------------------------------------------


@pytest.fixture(scope="module", autouse=True)
def _no_repo_local_mlruns_created() -> None:
    root_mlruns = Path.cwd() / "mlruns"
    project_mlruns = Path.cwd() / "backend" / "var" / "mlruns"
    assert not root_mlruns.exists()
    assert not project_mlruns.exists()
    yield
    assert not root_mlruns.exists(), "a real ./mlruns dir was created during test_tracking.py"
    assert not project_mlruns.exists(), (
        "a real backend/var/mlruns dir was created during test_tracking.py"
    )
