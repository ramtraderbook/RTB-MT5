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
import importlib.util
import json
import os
import shutil
import sys
import tempfile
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
from rtb.tracking import logger, store, translate
from rtb.tracking.store import default_tracking_root, tracking_uri


@pytest.fixture
def rootless_tmp_path():
    """Own a genuinely external layout even when pytest basetemp is in-repo."""
    parent = Path(os.environ.get("RTB_TEST_ROOTLESS_TEMP", tempfile.gettempdir())).resolve()
    for ancestor in (parent, *parent.parents):
        assert not ((ancestor / "pyproject.toml").is_file()
                    and (ancestor / "backend" / "src" / "rtb").is_dir()), ancestor
    owned = Path(tempfile.mkdtemp(prefix="rtb-rootless-", dir=parent))
    canonical = owned.resolve(strict=True)
    identity = owned.stat()
    marker = owned / ".rootless-owner"
    token = owned.name
    marker.write_text(token, encoding="utf-8")
    try:
        yield owned
    finally:
        # Preserve rather than delete if the exact owned directory changed.
        assert not owned.is_symlink() and owned.resolve(strict=True) == canonical
        assert canonical.parent == parent and owned.name.startswith("rtb-rootless-")
        current = owned.stat()
        assert (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino)
        assert not marker.is_symlink() and marker.read_text(encoding="utf-8") == token
        shutil.rmtree(owned)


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
        provenance_json='{"test":"walk-forward"}',
        provenance_sha256="a1d9bcf08edf4a76518f228b987fe8ad0893a064e70ae372acecb8d053779575",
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
    """Task 2.1/2.2: `tracking_uri()` needs no `mlflow` import and never
    creates a directory. It is a pure computation when given an explicit
    root; omitting the root resolves `default_tracking_root()`, which
    probes the filesystem and can fail closed (`phase-8-consolidated-audit
    R2` -- see that function's own tests)."""

    def test_default_root_resolves_to_an_absolute_file_uri_ending_in_backend_var_mlruns(
        self,
    ) -> None:
        uri = tracking_uri(default_tracking_root())

        assert uri.startswith("file://")
        assert uri.replace("\\", "/").rstrip("/").endswith("backend/var/mlruns")
        assert not (Path.cwd() / "backend" / "var" / "mlruns").exists()

    def test_omitting_the_root_uses_the_repo_anchored_default(self) -> None:
        """`phase-8-consolidated-audit R2`: the default moved from a
        module-level constant to a call-time resolution, so the
        no-argument call must still land on exactly the same place."""
        assert tracking_uri() == tracking_uri(default_tracking_root())

    def test_default_root_is_repo_anchored_not_cwd_dependent(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """FIX-1: the default root must resolve to the SAME absolute
        path regardless of the process's current working directory -- it
        is anchored to the repo (derived from `__file__`), never to
        `Path.cwd()`."""
        expected = default_tracking_root()
        monkeypatch.chdir(tmp_path)

        assert default_tracking_root() == expected
        assert default_tracking_root().is_absolute()


class TestRepoRootAnchoring:
    """FIX-E2: the default tracking root is anchored by a REPO MARKER
    walk, not by a hardcoded parent count.

    `_resolve_repo_root()` is exercised directly (it is private) because
    the failure mode under test -- an install layout in which no repo
    root exists above the module -- is exercised directly against a copy
    of the module (see the laziness test below). The public consequence
    (`default_tracking_root()`) is asserted separately."""

    def test_default_root_is_the_real_repo_backend_var_mlruns(self) -> None:
        """The editable/source-tree behavior is preserved EXACTLY: the
        default root is still `<repo>/backend/var/mlruns`, with `<repo>`
        derived independently here (from this test file's own location,
        `<repo>/backend/tests/test_tracking.py`) rather than from the
        module under test."""
        repo_root = Path(__file__).resolve().parents[2]

        assert default_tracking_root() == repo_root / "backend" / "var" / "mlruns"
        assert store._resolve_repo_root(Path(store.__file__).resolve()) == repo_root

    def test_repo_root_is_found_by_marker_not_by_parent_count(self, tmp_path: Path) -> None:
        """A synthetic, correctly-marked repo is resolved from an
        arbitrary depth below it -- the exact property the previous
        `parents[4]` arithmetic could not have: at this depth `parents[4]`
        would land INSIDE the fake repo (`backend/src`), not on its
        root."""
        fake_repo = tmp_path / "fake_repo"
        nested = fake_repo / "backend" / "src" / "rtb" / "tracking" / "deeper" / "store.py"
        nested.parent.mkdir(parents=True)
        (fake_repo / "pyproject.toml").write_text("", encoding="utf-8")
        nested.write_text("", encoding="utf-8")

        assert store._resolve_repo_root(nested) == fake_repo
        assert nested.parents[4] != fake_repo

    def test_non_editable_install_layout_fails_closed_instead_of_anchoring_in_the_venv(
        self, rootless_tmp_path: Path
    ) -> None:
        """FIX-E2's actual defect: for a non-editable install with no
        repo above it, the old `parents[4]` arithmetic silently anchored
        the store at `<venv>/backend/var/mlruns`. The marker walk must
        raise instead -- and the assertion on `parents[4]` pins exactly
        which wrong location is now refused."""
        tmp_path = rootless_tmp_path
        installed = tmp_path / "venv" / "Lib" / "site-packages" / "rtb" / "tracking" / "store.py"
        installed.parent.mkdir(parents=True)
        installed.write_text("", encoding="utf-8")

        assert installed.parents[4] == tmp_path / "venv"
        with pytest.raises(RuntimeError, match="repository marker"):
            store._resolve_repo_root(installed)

    def test_a_partial_marker_match_is_not_accepted_as_a_repo_root(
        self, rootless_tmp_path: Path
    ) -> None:
        """A lone `pyproject.toml` (an unrelated Python project up the
        tree) must NOT satisfy the walk -- both markers are required."""
        tmp_path = rootless_tmp_path
        unrelated = tmp_path / "other_project"
        module = unrelated / "somewhere" / "rtb" / "tracking" / "store.py"
        module.parent.mkdir(parents=True)
        (unrelated / "pyproject.toml").write_text("", encoding="utf-8")
        module.write_text("", encoding="utf-8")

        with pytest.raises(RuntimeError, match="repository marker"):
            store._resolve_repo_root(module)

    def test_a_rootless_layout_is_still_importable_and_usable_with_an_explicit_root(
        self, rootless_tmp_path: Path
    ) -> None:
        """`phase-8-consolidated-audit R2`: the fail-closed marker walk
        must run LAZILY, never while the module is being imported.

        The module's own source is loaded from a location with no repo
        root above it -- exactly the non-editable install layout FIX-E2
        refuses to anchor to. Executing that module must SUCCEED (the
        previous module-level `_REPO_ROOT = _resolve_repo_root(...)`
        raised right here, so `import rtb.tracking` itself was
        impossible, and the error's own advertised remedy -- pass an
        explicit root -- could never be followed). Only the caller that
        actually asks for the default gets the RuntimeError."""
        tmp_path = rootless_tmp_path
        orphan = tmp_path / "site-packages" / "rtb" / "tracking" / "store.py"
        orphan.parent.mkdir(parents=True)
        orphan.write_text(Path(store.__file__).read_text(encoding="utf-8"), encoding="utf-8")

        spec = importlib.util.spec_from_file_location("rtb_tracking_store_orphan", orphan)
        assert spec is not None and spec.loader is not None
        orphan_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(orphan_module)  # must not raise

        explicit_root = tmp_path / "caller_supplied_root"
        assert orphan_module.tracking_uri(explicit_root) == explicit_root.absolute().as_uri()
        with pytest.raises(RuntimeError, match="repository marker"):
            orphan_module.default_tracking_root()
        with pytest.raises(RuntimeError, match="repository marker"):
            orphan_module.tracking_uri()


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


class TestRunTags:
    """FIX-E1: `rtb.run_hash` is a REQUIRED, always-emitted deterministic
    identity tag -- it used to default to `None` and be silently omitted,
    which allowed a successfully logged run to carry no run identity at
    all."""

    def test_run_tags_always_carries_the_deterministic_run_hash(self) -> None:
        tags = translate.run_tags(
            strategy=_fixture_strategy(),
            candidate=_fixture_candidate(),
            backtest_run_hash="b" * 64,
        )

        assert tags["rtb.run_hash"] == "b" * 64
        assert tags["rtb.strategy_id"] == "strat_track"
        assert tags["rtb.candidate_state"] == "MONTE_CARLO_PASSED"
        # `code_sha256` stays legitimately optional -- a candidate only
        # gets one when it is frozen into an approved package.
        assert "rtb.code_sha256" not in tags

    def test_run_tags_cannot_be_called_without_a_run_hash(self) -> None:
        """The no-hash path is a HARD ERROR by design (option chosen for
        FIX-E1): every candidate reachable by this module went through the
        Monte-Carlo gate, which guarantees a persisted `backtests` row
        whose `run_hash` column is `NOT NULL` -- so no legitimate caller
        can be unable to supply it, and the parameter carries no
        default."""
        with pytest.raises(TypeError, match="backtest_run_hash"):
            translate.run_tags(  # type: ignore[call-arg]
                strategy=_fixture_strategy(), candidate=_fixture_candidate()
            )

    @pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
    def test_run_tags_rejects_a_blank_run_hash(self, blank: str) -> None:
        """Blank is the one value that would satisfy the signature while
        still producing an unidentifiable run -- it is refused loudly
        instead of being tagged."""
        with pytest.raises(ValueError, match="run_hash"):
            translate.run_tags(
                strategy=_fixture_strategy(),
                candidate=_fixture_candidate(),
                backtest_run_hash=blank,
            )

    @pytest.mark.parametrize("not_a_string", [None, 12345, b"b" * 64])
    def test_run_tags_rejects_a_non_string_run_hash_with_the_same_error(
        self, not_a_string: object
    ) -> None:
        """`phase-8-consolidated-audit R2`: `None` was the VALID default
        before FIX-E1 made the parameter required, so it is exactly what
        an out-of-tree caller written against the old signature still
        passes. It used to reach `.strip()` and surface as a raw
        `AttributeError: 'NoneType' object has no attribute 'strip'`
        instead of the ValueError written for the identity-less case."""
        with pytest.raises(ValueError, match="run_hash"):
            translate.run_tags(
                strategy=_fixture_strategy(),
                candidate=_fixture_candidate(),
                backtest_run_hash=not_a_string,  # type: ignore[arg-type]
            )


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
                backtest_run_hash="b" * 64,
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

    def test_logging_without_a_run_hash_is_refused_before_any_run_exists(
        self, tmp_path: Path
    ) -> None:
        """FIX-E1 at the logger boundary: `backtest_run_hash` has no
        default (`TypeError`), and a blank one is rejected by
        `translate.run_tags()` BEFORE `client.create_run()` -- so a
        rejected call leaves no half-logged, identity-less run behind in
        the store (not even a `FAILED` one)."""
        common = {
            "strategy": _fixture_strategy(),
            "campaign": _fixture_campaign(),
            "candidate": _fixture_candidate(),
            "oos": _fixture_oos(),
            "walk_forward": _fixture_walk_forward(),
            "sensitivity": _fixture_sensitivity(),
            "monte_carlo": _fixture_monte_carlo(),
        }

        with pytest.raises(TypeError, match="backtest_run_hash"):
            logger.log_candidate_run(**common, tracking_root=tmp_path)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="run_hash"):
            logger.log_candidate_run(
                **common,  # type: ignore[arg-type]
                backtest_run_hash="   ",
                tracking_root=tmp_path,
            )

        client = MlflowClient(tracking_uri=tracking_uri(tmp_path))
        experiment = client.get_experiment_by_name(_fixture_campaign().campaign_id)
        # `phase-8-round2` R2-E4: this used to tolerate the weak guarantee
        # ("no RUN was created"), because `_resolve_experiment_id()` ran
        # BEFORE the run-hash validation and so a refused call still left an
        # empty experiment behind. Validation now happens before any store
        # state is created, so the strong guarantee holds: a rejected call
        # leaves NOTHING -- not even the experiment.
        assert experiment is None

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
            backtest_run_hash="b" * 64,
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
            backtest_run_hash="b" * 64,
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
            backtest_run_hash="b" * 64,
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
