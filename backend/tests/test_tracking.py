"""Unit + hygiene tests for `rtb.tracking` (Phase 8c, change
`phase-8c-mlflow-tracking`).

Standard mode (strict TDD disabled, per `sdd/rtb-mt5/testing-capabilities`
#2833). Every test that touches an MLflow store passes an explicit
`tmp_path`-derived `tracking_root` -- the module-scoped autouse guard at
the bottom of this file proves neither a real `./mlruns` nor
`backend/var/mlruns` is ever created by running this file."""

from __future__ import annotations

import ast
import copy
import json
import sys
from dataclasses import replace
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

    def test_default_root_is_repo_anchored_not_cwd_dependent(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """FIX-1: `DEFAULT_TRACKING_ROOT` must resolve to the SAME
        absolute path regardless of the process's current working
        directory -- it is anchored to the repo (derived from
        `__file__`), never to `Path.cwd()`."""
        expected = DEFAULT_TRACKING_ROOT
        monkeypatch.chdir(tmp_path)

        import importlib

        from rtb.tracking import store as store_module

        importlib.reload(store_module)
        try:
            assert store_module.DEFAULT_TRACKING_ROOT == expected
            assert store_module.DEFAULT_TRACKING_ROOT.is_absolute()
        finally:
            importlib.reload(store_module)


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
            # FIX-4: `candidate.params_json = '{"period": 14}'`'s scalar
            # entries are namespaced `param.<key>` and included browsably.
            "param.period": "14",
        }
        assert isinstance(params["generation"], int)
        assert isinstance(params["complexity_score"], str)

    def test_run_params_skips_non_scalar_and_over_long_candidate_params(self) -> None:
        """FIX-4: nested (non-scalar) `params_json` entries are skipped
        rather than raised on, and an over-long value is skipped too --
        both without breaking the rest of `run_params()`."""
        strategy = _fixture_strategy()
        campaign = _fixture_campaign()
        candidate = _fixture_candidate()
        candidate = replace(
            candidate,
            params_json=json.dumps(
                {
                    "period": 14,
                    "nested": {"a": 1},
                    "listy": [1, 2, 3],
                    "too_long": "x" * 1000,
                    "flag": True,
                }
            ),
        )

        params = translate.run_params(strategy, campaign, candidate)

        assert params["param.period"] == "14"
        assert params["param.flag"] == "True"
        assert "param.nested" not in params
        assert "param.listy" not in params
        assert "param.too_long" not in params


class TestRunMetrics:
    """FIX-7: Monte-Carlo metric hygiene -- identity/config fields
    (`seed`, `n_simulations`) are never logged as metrics, and the
    unpack loop never overwrites the fixed, authoritative `mc.passed`/
    `mc.real_max_drawdown` entries."""

    def test_mc_seed_and_n_simulations_are_not_logged_as_metrics(self) -> None:
        oos = _fixture_oos()
        walk_forward = _fixture_walk_forward()
        sensitivity = _fixture_sensitivity()
        monte_carlo = _fixture_monte_carlo()

        metrics = translate.run_metrics(
            oos=oos, walk_forward=walk_forward, sensitivity=sensitivity, monte_carlo=monte_carlo
        )

        assert "mc.seed" not in metrics
        assert "mc.n_simulations" not in metrics

    def test_mc_fixed_authoritative_metrics_are_not_overwritten_by_the_unpack_loop(
        self,
    ) -> None:
        oos = _fixture_oos()
        walk_forward = _fixture_walk_forward()
        sensitivity = _fixture_sensitivity()
        monte_carlo = _fixture_monte_carlo()

        metrics = translate.run_metrics(
            oos=oos, walk_forward=walk_forward, sensitivity=sensitivity, monte_carlo=monte_carlo
        )

        assert metrics["mc.passed"] == 1.0
        assert metrics["mc.real_max_drawdown"] == monte_carlo.real_max_drawdown

    def test_mc_genuine_float_measurements_are_still_logged_as_metrics(self) -> None:
        oos = _fixture_oos()
        walk_forward = _fixture_walk_forward()
        sensitivity = _fixture_sensitivity()
        monte_carlo = _fixture_monte_carlo()

        metrics = translate.run_metrics(
            oos=oos, walk_forward=walk_forward, sensitivity=sensitivity, monte_carlo=monte_carlo
        )

        assert metrics["mc.dd_p50"] == 50.0
        assert metrics["mc.risk_of_ruin"] == 0.01
        assert metrics["mc.losing_streak_max"] == 5.0


class TestVerbatimArtifacts:
    """Task 2.5/2.6: every `*_json` column returned byte-identical to
    the fixture value, never re-serialized."""

    def test_verbatim_artifacts_are_byte_identical_to_inputs(self) -> None:
        candidate = _fixture_candidate()
        oos = _fixture_oos()
        walk_forward = _fixture_walk_forward()
        sensitivity = _fixture_sensitivity()
        monte_carlo = _fixture_monte_carlo()

        artifacts = translate.verbatim_artifacts(
            candidate=candidate,
            oos=oos,
            walk_forward=walk_forward,
            sensitivity=sensitivity,
            monte_carlo=monte_carlo,
        )

        assert artifacts["evidence/candidate_params.json"] == candidate.params_json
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
        """FIX-2: snapshot each input via `copy.deepcopy` BEFORE calling
        the translate functions, then compare the (still-live) inputs
        against their pre-call snapshots AFTER. Binding `before`/`after`
        to the SAME object references (as the previous version of this
        test did) makes `before == after` vacuously true even under
        mutation -- deepcopy gives this test real failure power."""
        strategy = _fixture_strategy()
        campaign = _fixture_campaign()
        candidate = _fixture_candidate()
        oos = _fixture_oos()
        walk_forward = _fixture_walk_forward()
        sensitivity = _fixture_sensitivity()
        monte_carlo = _fixture_monte_carlo()

        strategy_before = copy.deepcopy(strategy)
        campaign_before = copy.deepcopy(campaign)
        candidate_before = copy.deepcopy(candidate)
        oos_before = copy.deepcopy(oos)
        walk_forward_before = copy.deepcopy(walk_forward)
        sensitivity_before = copy.deepcopy(sensitivity)
        monte_carlo_before = copy.deepcopy(monte_carlo)

        translate.run_params(strategy, campaign, candidate)
        translate.run_metrics(
            oos=oos, walk_forward=walk_forward, sensitivity=sensitivity, monte_carlo=monte_carlo
        )
        translate.run_tags(
            strategy=strategy,
            candidate=candidate,
            code_sha256="a" * 64,
            backtest_run_hash="b" * 64,
        )
        translate.verbatim_artifacts(
            candidate=candidate,
            oos=oos,
            walk_forward=walk_forward,
            sensitivity=sensitivity,
            monte_carlo=monte_carlo,
        )

        assert strategy == strategy_before
        assert campaign == campaign_before
        assert candidate == candidate_before
        assert oos == oos_before
        assert walk_forward == walk_forward_before
        assert sensitivity == sensitivity_before
        assert monte_carlo == monte_carlo_before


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

    def test_does_not_leak_ambient_global_tracking_uri(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """FIX-5: `log_candidate_run()` must issue every MLflow
        operation through an `MlflowClient` bound to its OWN explicitly
        resolved `tracking_uri`, never the ambient global -- set a
        sentinel global tracking URI before the call and assert it is
        UNCHANGED afterward (proving the call never read/wrote it).
        `monkeypatch.delenv` restores `MLFLOW_ALLOW_FILE_STORE` for the
        rest of the suite regardless of test outcome."""
        strategy = _fixture_strategy()
        campaign = _fixture_campaign()
        candidate = _fixture_candidate()
        oos = _fixture_oos()
        walk_forward = _fixture_walk_forward()
        sensitivity = _fixture_sensitivity()
        monte_carlo = _fixture_monte_carlo()

        monkeypatch.delenv("MLFLOW_ALLOW_FILE_STORE", raising=False)
        original_uri = mlflow.get_tracking_uri()
        sentinel_uri = "file:///sentinel-must-never-be-touched"
        mlflow.set_tracking_uri(sentinel_uri)
        try:
            logger.log_candidate_run(
                strategy=strategy,
                campaign=campaign,
                candidate=candidate,
                oos=oos,
                walk_forward=walk_forward,
                sensitivity=sensitivity,
                monte_carlo=monte_carlo,
                tracking_root=tmp_path,
            )
            assert mlflow.get_tracking_uri() == sentinel_uri
        finally:
            mlflow.set_tracking_uri(original_uri)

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
        assert run.data.tags["rtb.candidate_state"] == candidate.state
        assert run.data.params["candidate_id"] == candidate.candidate_id
        assert run.data.params["param.period"] == "14"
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
            candidate=candidate,
            oos=oos,
            walk_forward=walk_forward,
            sensitivity=sensitivity,
            monte_carlo=monte_carlo,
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

    def test_multiline_json_artifact_is_byte_exact_including_embedded_newlines(
        self, tmp_path: Path
    ) -> None:
        """FIX-6: `mlflow.log_text()` opens its temp file with DEFAULT
        newline translation -- on Windows, a bare `\\n` inside the
        string becomes `\\r\\n` on disk, silently corrupting a
        multi-line `*_json` artifact's stored bytes. This test's
        `oos.metrics_json` fixture CONTAINS an embedded `\\n`: it MUST
        FAIL against the old `mlflow.log_text` path and PASS once the
        artifact is written via a byte-exact mechanism (`newline=""` +
        `log_artifact`)."""
        strategy = _fixture_strategy()
        campaign = _fixture_campaign()
        candidate = _fixture_candidate()
        oos = _fixture_oos()
        oos = replace(oos, metrics_json='{\n  "net_profit": 100.0,\n  "trades": 5\n}\n')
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

        uri = tracking_uri(tmp_path)
        local_path = mlflow.artifacts.download_artifacts(
            run_id=run_id, artifact_path="evidence/oos_metrics.json", tracking_uri=uri
        )
        actual_bytes = Path(local_path).read_bytes()
        assert actual_bytes == oos.metrics_json.encode("utf-8")


# --- Task 3.5/3.6: cwd guard -- module-scoped so it wraps every test in
# this file, proving none of them ever created a real store outside its
# own `tmp_path`. -----------------------------------------------------


@pytest.fixture(scope="module", autouse=True)
def _no_repo_local_mlruns_created() -> None:
    """FIX-3: assert a BEFORE/AFTER DELTA (this test file never NEWLY
    CREATES either location), not outright non-existence at setup.

    The previous version asserted `not root_mlruns.exists()` /
    `not project_mlruns.exists()` unconditionally at setup, which fails
    for a non-defect reason whenever the documented manual demo
    (`python backend/tests/test_tracking_demo.py`) has legitimately
    created a persistent, gitignored `backend/var/mlruns` on this
    machine beforehand. The real intent -- these tests must never WRITE
    to those locations, they always use a `tmp_path`-derived store -- is
    preserved by comparing existence state before and after instead."""
    root_mlruns = Path.cwd() / "mlruns"
    project_mlruns = Path.cwd() / "backend" / "var" / "mlruns"
    root_existed_before = root_mlruns.exists()
    project_existed_before = project_mlruns.exists()
    yield
    assert root_mlruns.exists() == root_existed_before, (
        "a real ./mlruns dir was newly created or removed during test_tracking.py"
    )
    assert project_mlruns.exists() == project_existed_before, (
        "a real backend/var/mlruns dir was newly created or removed during test_tracking.py"
    )
